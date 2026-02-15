import numpy as np


def _norm_lap_distance(dist: float, lap_length: float) -> float:
    """
    Keep distance within a lap in [0, lap_length).
    Prevents weird ordering when distance wraps or slightly exceeds lap length.
    """
    if lap_length <= 0:
        return dist
    return dist % lap_length


def _get_track_status_at_time(t: float, track_status_list: list) -> str:
    """
    Get the track status (GREEN/YELLOW/RED/SC/VSC) at a given time.
    Returns the most recent status before or at time t.
    """
    if not track_status_list:
        return "GREEN"

    current_status = "GREEN"
    for status_entry in track_status_list:
        if status_entry["t"] <= t:
            current_status = status_entry["status"]
        else:
            break
    return current_status


def _get_active_messages(t: float, race_control: dict, message_duration: float = 10.0) -> list:
    """
    Get race director messages active at time t (within message_duration seconds).
    """
    messages = []

    # Blue flags
    for msg in race_control.get("blue_flags", []):
        age = t - msg["t"]
        if 0 <= age <= message_duration:
            messages.append({
                "type": "blue_flag",
                "driver": msg.get("driver", ""),
                "message": msg.get("message", "BLUE FLAG"),
                "age": age,
            })

    # Penalties
    for msg in race_control.get("penalties", []):
        age = t - msg["t"]
        if 0 <= age <= message_duration:
            messages.append({
                "type": "penalty",
                "driver": msg.get("driver", ""),
                "message": msg.get("message", "PENALTY"),
                "age": age,
            })

    # Track limits
    for msg in race_control.get("track_limits", []):
        age = t - msg["t"]
        if 0 <= age <= message_duration:
            messages.append({
                "type": "track_limit",
                "driver": msg.get("driver", ""),
                "message": msg.get("message", "TRACK LIMITS"),
                "age": age,
            })

    # Sort by age (most recent first)
    messages.sort(key=lambda x: x["age"])
    return messages[:5]  # Limit to 5 most recent


def _get_qualifying_phase(t: float, segments: list) -> str:
    """
    Determine the current qualifying phase from time and segment boundaries.
    Returns one of: "Q1", "Q2", "Q3", "BREAK", "FINISHED", or "PRE"
    """
    if not segments:
        return "Q1"

    for seg in segments:
        if seg["start"] <= t <= seg["end"]:
            return seg["name"]

    # Check if between segments (break)
    for i in range(len(segments) - 1):
        if segments[i]["end"] < t < segments[i + 1]["start"]:
            return "BREAK"

    # Before first segment
    if t < segments[0]["start"]:
        return "PRE"

    # After last segment
    if t > segments[-1]["end"]:
        return "FINISHED"

    return "Q1"


def build_frames(
    resampled: dict,
    timeline: np.ndarray,
    lap_length: float,
    tyre_map: dict | None = None,
    weather_data=None,
    race_control: dict | None = None,
    sector_data: tuple | None = None,
    pit_data: dict | None = None,
    t0: float = 0.0,
    session_type: str = "R",
    qualifying_results: dict | None = None,
    qualifying_segments: dict | None = None,
    total_laps: int | None = None,
):
    """
    Build per-frame driver states + compute positions.

    Correct position metric (robust across lap resets):
        progress = (lap_i - 1) * lap_length + (distance % lap_length)

    Args:
        resampled: dict[drv] -> arrays (x,y,distance,speed,lap,gear,drs,throttle,brake,...)
        timeline: replay time axis (seconds), shape (N,)
        lap_length: estimated lap length in meters
        tyre_map: dict[drv][lap_number] -> compound string (e.g., "SOFT", "MEDIUM", ...)
        weather_data: pandas DataFrame with weather information (optional)
        race_control: dict with track_status, blue_flags, penalties, track_limits (optional)
        sector_data: tuple of (driver_sectors, overall_bests) (optional)
        pit_data: dict with pit_stops, stints, max_speeds (optional)
    """
    n_frames = len(timeline)
    drivers = list(resampled.keys())

    # Pull arrays once (faster than indexing dict repeatedly)
    x_by = {d: resampled[d]["x"] for d in drivers}
    y_by = {d: resampled[d]["y"] for d in drivers}
    speed_by = {d: resampled[d]["speed"] for d in drivers}
    dist_by = {d: resampled[d]["distance"] for d in drivers}
    lap_by = {d: resampled[d]["lap"] for d in drivers}
    gear_by = {d: resampled[d]["gear"] for d in drivers}
    drs_by = {d: resampled[d]["drs"] for d in drivers}

    throttle_by = {d: resampled[d].get("throttle", None) for d in drivers}
    brake_by = {d: resampled[d].get("brake", None) for d in drivers}

    # Unpack sector data
    driver_sectors = {}
    overall_bests = {"s1": None, "s2": None, "s3": None, "lap": None, "fastest_driver": None, "fastest_lap_num": None}
    if sector_data is not None:
        driver_sectors, overall_bests = sector_data

    # Unpack pit data
    stints_data = {}
    if pit_data is not None:
        stints_data = pit_data.get("stints", {})

    # Track status list for lookup
    track_status_list = []
    if race_control is not None:
        track_status_list = race_control.get("track_status", [])

    # Build a list of fastest lap events (when each new fastest lap was set)
    # This tracks the progression of fastest laps during the session
    # We track ALL fastest lap changes (including baseline) for display purposes,
    # but mark which ones should trigger the banner (only improvements, not the first lap)
    fastest_lap_timeline = []  # All fastest lap holders in chronological order
    fastest_lap_events = []  # Only improvements that trigger the banner
    current_fastest = float("inf")

    if driver_sectors:
        all_lap_completions = []
        for drv, laps in driver_sectors.items():
            for lap_num, lap_data in laps.items():
                lap_time = lap_data.get("lap_time")
                s3_time = lap_data.get("s3_time")  # When lap was completed
                # Skip deleted or inaccurate laps
                if lap_data.get("deleted", False) or not lap_data.get("accurate", True):
                    continue
                if lap_time is not None and s3_time is not None and lap_time > 0:
                    all_lap_completions.append((s3_time, drv, lap_time, lap_num))

        # Sort by completion time
        all_lap_completions.sort(key=lambda x: x[0])

        # Track when fastest lap improved
        first_lap_seen = False
        for s3_time, drv, lap_time, lap_num in all_lap_completions:
            if lap_time < current_fastest:
                # Record in timeline (for tracking who holds fastest at each time)
                fastest_lap_timeline.append({
                    "time": s3_time,
                    "driver": drv,
                    "lap_time": lap_time,
                    "lap_num": lap_num,
                })

                if first_lap_seen:
                    # Only record as banner-triggering event if it beats a previous lap
                    fastest_lap_events.append({
                        "time": s3_time,
                        "driver": drv,
                        "lap_time": lap_time,
                        "lap_num": lap_num,
                    })
                else:
                    # First lap sets the baseline but doesn't trigger the banner
                    first_lap_seen = True

                current_fastest = lap_time

    # For qualifying: pre-compute lap completion events per driver
    # sorted by time, so we can progressively track best laps
    is_qualifying = session_type in ("Q", "SQ")
    quali_lap_events = []  # (completion_time, driver, lap_time)
    if is_qualifying and driver_sectors:
        for drv, laps in driver_sectors.items():
            for lap_num, lap_data in laps.items():
                lap_time = lap_data.get("lap_time")
                s3_time = lap_data.get("s3_time")
                # Skip deleted or inaccurate laps
                if lap_data.get("deleted", False) or not lap_data.get("accurate", True):
                    continue
                if lap_time is not None and s3_time is not None and lap_time > 0:
                    quali_lap_events.append((s3_time, drv, lap_time))
        quali_lap_events.sort(key=lambda x: x[0])

    # Track previous positions for overtake detection
    prev_positions = {}

    # Race finish tracking
    is_race = session_type in ("R", "S")
    race_finished = False
    frozen_positions = None  # positions dict frozen at race end
    finished_gaps = {}  # drv -> frozen gap when they cross the finish line

    frames = []

    for i in range(n_frames):
        t = float(timeline[i])

        # Compute progress for ordering
        progress_list = []
        for d in drivers:
            lap_i = int(lap_by[d][i])
            if lap_i < 1:
                lap_i = 1

            dist_i = float(dist_by[d][i])
            lap_dist = _norm_lap_distance(dist_i, lap_length)
            progress = float((lap_i - 1) * lap_length + lap_dist)

            progress_list.append((d, progress))

        # Sort leader first
        progress_list.sort(key=lambda x: x[1], reverse=True)

        positions = {drv: pos for pos, (drv, _) in enumerate(progress_list, start=1)}
        prog_map = {drv: prog for drv, prog in progress_list}

        # Detect position changes (overtakes)
        position_changes = []
        if prev_positions:
            for d in drivers:
                curr_pos = positions.get(d, 0)
                prev_pos = prev_positions.get(d, curr_pos)
                if curr_pos < prev_pos:  # Driver gained position
                    # Find who they passed
                    passed_driver = None
                    for other_d, other_pos in positions.items():
                        if other_d != d and other_pos == curr_pos + 1:
                            # Check if this driver was ahead before
                            if prev_positions.get(other_d, 0) < prev_pos:
                                passed_driver = other_d
                                break
                    position_changes.append({
                        "driver": d,
                        "from_pos": prev_pos,
                        "to_pos": curr_pos,
                        "passed": passed_driver,
                        "t": t,
                    })

        prev_positions = positions.copy()

        driver_states = {}

        for d in drivers:
            lap_i = int(lap_by[d][i])
            if lap_i < 1:
                lap_i = 1

            compound = None
            if tyre_map is not None:
                compound = tyre_map.get(d, {}).get(lap_i, None)

            st = {
                "x": float(x_by[d][i]),
                "y": float(y_by[d][i]),
                "speed": float(speed_by[d][i]),
                "distance": float(dist_by[d][i]),
                "lap": int(lap_i),
                "gear": int(gear_by[d][i]),
                "drs": int(drs_by[d][i]),
                "progress": float(prog_map[d]),
                "pos": int(positions[d]),
                "compound": compound,  # used by leaderboard tyre icons
            }

            # Optional inputs
            if throttle_by[d] is not None:
                st["throttle"] = float(throttle_by[d][i])
            if brake_by[d] is not None:
                st["brake"] = float(brake_by[d][i])

            # Add sector times for current lap
            if d in driver_sectors and lap_i in driver_sectors[d]:
                lap_sector_data = driver_sectors[d][lap_i]
                st["sector_times"] = {
                    "s1": lap_sector_data.get("s1"),
                    "s2": lap_sector_data.get("s2"),
                    "s3": lap_sector_data.get("s3"),
                }
                st["lap_time"] = lap_sector_data.get("lap_time")
            else:
                st["sector_times"] = {"s1": None, "s2": None, "s3": None}
                st["lap_time"] = None

            # Add stint/tyre strategy info
            driver_stints = stints_data.get(d, [])
            current_stint = 1
            tyre_life = 0
            pit_count = 0

            for stint_info in driver_stints:
                if stint_info["start_lap"] <= lap_i <= stint_info["end_lap"]:
                    current_stint = stint_info["stint"]
                    # Calculate tyre life as laps since stint start
                    tyre_life = lap_i - stint_info["start_lap"] + 1
                    break
                elif stint_info["start_lap"] > lap_i:
                    break

            pit_count = max(0, current_stint - 1)

            st["stint"] = current_stint
            st["tyre_life"] = tyre_life
            st["pit_count"] = pit_count

            driver_states[d] = st

        # Race gap calculation: stable gaps using leader's lap time
        if is_race and not race_finished:
            # Find leader (first in progress_list)
            leader_drv = progress_list[0][0] if progress_list else None
            leader_lap = int(lap_by[leader_drv][i]) if leader_drv else 1

            # Get leader's last completed lap time from sector data
            leader_lap_time = None
            if leader_drv and leader_drv in driver_sectors:
                # Search backwards from current lap for a valid lap time
                for check_lap in range(leader_lap, 0, -1):
                    lap_data = driver_sectors[leader_drv].get(check_lap)
                    if lap_data and lap_data.get("lap_time") and lap_data["lap_time"] > 0:
                        if not lap_data.get("deleted", False) and lap_data.get("accurate", True):
                            leader_lap_time = lap_data["lap_time"]
                            break

            # Compute leader speed reference
            leader_speed = None  # m/s
            if leader_lap_time and lap_length > 0:
                leader_speed = lap_length / leader_lap_time

            leader_progress = prog_map.get(leader_drv, 0)

            for d in drivers:
                drv_st = driver_states.get(d)
                if not drv_st:
                    continue

                drv_progress = drv_st["progress"]

                if d == leader_drv:
                    drv_st["gap_to_leader"] = 0.0
                    drv_st["laps_behind"] = 0
                else:
                    # Use progress-based laps behind (not lap counter difference)
                    # so "+1 Lap" only shows when truly a full lap behind
                    dist_gap = max(0, leader_progress - drv_progress)
                    laps_behind = int(dist_gap / lap_length) if lap_length > 0 else 0
                    drv_st["laps_behind"] = laps_behind

                    if laps_behind > 0:
                        # Lapped driver — don't show time gap
                        drv_st["gap_to_leader"] = None
                    elif leader_speed and leader_speed > 0:
                        # Same lap — use stable gap
                        drv_st["gap_to_leader"] = round(dist_gap / leader_speed, 1)
                    else:
                        # Fallback: instantaneous speed
                        drv_speed = max(drv_st["speed"] / 3.6, 1)
                        drv_st["gap_to_leader"] = round(dist_gap / drv_speed, 1)

            # Race finished detection
            if total_laps and leader_drv and leader_lap >= total_laps:
                race_finished = True
                frozen_positions = positions.copy()
                # Freeze the leader's gap immediately
                finished_gaps[leader_drv] = 0.0

        elif is_race and race_finished:
            # Freeze positions from the frame where race ended
            if frozen_positions:
                for d in drivers:
                    if d in driver_states and d in frozen_positions:
                        driver_states[d]["pos"] = frozen_positions[d]
                        positions[d] = frozen_positions[d]

            # Find leader for gap reference
            leader_drv = None
            for d, pos in frozen_positions.items():
                if pos == 1:
                    leader_drv = d
                    break

            leader_progress = prog_map.get(leader_drv, 0) if leader_drv else 0

            leader_lap_time = None
            if leader_drv and leader_drv in driver_sectors:
                leader_lap = int(lap_by[leader_drv][i]) if leader_drv else 1
                for check_lap in range(leader_lap, 0, -1):
                    lap_data = driver_sectors[leader_drv].get(check_lap)
                    if lap_data and lap_data.get("lap_time") and lap_data["lap_time"] > 0:
                        if not lap_data.get("deleted", False) and lap_data.get("accurate", True):
                            leader_lap_time = lap_data["lap_time"]
                            break

            leader_speed = (lap_length / leader_lap_time) if (leader_lap_time and lap_length > 0) else None

            for d in drivers:
                drv_st = driver_states.get(d)
                if not drv_st:
                    continue

                if d in finished_gaps:
                    # Already crossed the line — use frozen gap
                    drv_st["gap_to_leader"] = finished_gaps[d]
                    dist_gap = max(0, leader_progress - drv_st["progress"])
                    drv_st["laps_behind"] = int(dist_gap / lap_length) if lap_length > 0 else 0
                else:
                    # Still running — compute live gap
                    drv_progress = drv_st["progress"]
                    dist_gap = max(0, leader_progress - drv_progress)
                    laps_behind = int(dist_gap / lap_length) if lap_length > 0 else 0
                    drv_st["laps_behind"] = laps_behind

                    if laps_behind > 0:
                        drv_st["gap_to_leader"] = None
                    elif leader_speed and leader_speed > 0:
                        drv_st["gap_to_leader"] = round(dist_gap / leader_speed, 1)
                    else:
                        drv_st["gap_to_leader"] = None

                    # Check if this driver just crossed the finish line
                    drv_lap = drv_st["lap"]
                    if total_laps and drv_lap >= total_laps:
                        # Freeze their gap at this moment
                        finished_gaps[d] = drv_st["gap_to_leader"]

        # Qualifying: compute best/last lap times and recompute positions
        quali_order = []
        if is_qualifying:
            # Track best and last lap for each driver up to time t
            driver_best = {}  # drv -> best lap time
            driver_last = {}  # drv -> last completed lap time
            for evt_time, evt_drv, evt_lap_time in quali_lap_events:
                if evt_time > t:
                    break
                driver_last[evt_drv] = evt_lap_time
                if evt_drv not in driver_best or evt_lap_time < driver_best[evt_drv]:
                    driver_best[evt_drv] = evt_lap_time

            # Add qualifying fields to each driver state
            for d in drivers:
                if d in driver_states:
                    # Use segment-appropriate best time when results available
                    if qualifying_results and d in qualifying_results and d in driver_best:
                        qr = qualifying_results[d]
                        driver_states[d]["best_lap_time"] = qr.get("best_time") or driver_best.get(d)
                    else:
                        driver_states[d]["best_lap_time"] = driver_best.get(d)
                    driver_states[d]["last_lap_time"] = driver_last.get(d)

            # Recompute positions using segment-aware ordering if results available
            if qualifying_results:
                # Segment priority: Q3 > Q2 > Q1
                seg_priority = {"Q3": 0, "Q2": 1, "Q1": 2}

                def _quali_sort_key(drv):
                    qr = qualifying_results.get(drv)
                    if drv not in driver_best:
                        # No time yet: sort to end, use official position if available
                        return (3, qr["position"] if qr and qr.get("position") else 99)
                    if qr:
                        # Use official segment and best time within that segment
                        seg = qr.get("best_segment", "Q1")
                        seg_time = qr.get("best_time") or driver_best[drv]
                        return (seg_priority.get(seg, 2), seg_time)
                    # Fallback: sort by overall best time
                    return (2, driver_best[drv])

                quali_order = sorted(drivers, key=_quali_sort_key)
            else:
                # Fallback: sort by overall best time (no segment data)
                drivers_with_time = [(d, driver_best[d]) for d in drivers if d in driver_best]
                drivers_without_time = [d for d in drivers if d not in driver_best]
                drivers_with_time.sort(key=lambda x: x[1])
                quali_order = [d for d, _ in drivers_with_time] + drivers_without_time

            for pos_idx, d in enumerate(quali_order):
                if d in driver_states:
                    driver_states[d]["pos"] = pos_idx + 1
                    positions[d] = pos_idx + 1

        # Add weather data for this frame if available
        weather_dict = {}
        if weather_data is not None and not weather_data.empty:
            # Find closest weather entry to current time
            import pandas as pd

            t_delta = pd.Timedelta(seconds=t + t0)
            idx = (weather_data["Time"] - t_delta).abs().idxmin()
            weather_row = weather_data.loc[idx]
            weather_dict = {
                "AirTemp": float(weather_row.get("AirTemp", 0)),
                "TrackTemp": float(weather_row.get("TrackTemp", 0)),
                "Humidity": float(weather_row.get("Humidity", 0)),
                "Rainfall": bool(weather_row.get("Rainfall", False)),
            }

        # Get track status at this time
        track_status = _get_track_status_at_time(t, track_status_list)

        # Get active race director messages
        race_messages = []
        if race_control is not None:
            race_messages = _get_active_messages(t, race_control)

        # Fastest lap info (for banner and display)
        # Use timeline to track who holds fastest at this time
        # Use events to determine when to show the banner (only for improvements)
        current_fl_driver = None
        current_fl_time = None
        current_fl_lap = None

        # Find who holds the fastest lap at this time (from timeline)
        for entry in fastest_lap_timeline:
            if entry["time"] <= t:
                current_fl_driver = entry["driver"]
                current_fl_time = entry["lap_time"]
                current_fl_lap = entry["lap_num"]
            else:
                break  # Timeline is sorted by time

        # Check if a banner-triggering event occurred recently
        fl_set_time = None
        for event in fastest_lap_events:
            if event["time"] <= t:
                fl_set_time = event["time"]
            else:
                break  # Events are sorted by time

        fastest_lap_info = {
            "driver": current_fl_driver,
            "time": current_fl_time,
            "lap_num": current_fl_lap,
            "is_new": False,  # True if just set (within 5 seconds)
        }

        # Mark as new if a fastest lap EVENT was set within the last 5 seconds
        # (baseline laps don't trigger the banner, only improvements do)
        if fl_set_time is not None and 0 <= (t - fl_set_time) <= 5.0:
            fastest_lap_info["is_new"] = True

        # Qualifying phase tracking
        qualifying_phase = None
        if qualifying_segments and qualifying_segments.get("segments"):
            seg_list = qualifying_segments["segments"]
            current_phase = _get_qualifying_phase(t, seg_list)
            qualifying_phase = {"current": current_phase, "transition": None}

        frame_dict = {
            "t": t,
            "drivers": driver_states,
            "weather": weather_dict,
            "track_status": track_status,
            "race_messages": race_messages,
            "fastest_lap": fastest_lap_info,
            "position_changes": position_changes,
            "overall_bests": overall_bests,
            "session_type": session_type,
            "qualifying_phase": qualifying_phase,
        }
        if is_race:
            frame_dict["race_finished"] = race_finished
        frames.append(frame_dict)

    # Post-process: detect qualifying phase transitions
    if qualifying_segments and qualifying_segments.get("segments"):
        transition_messages = {
            ("Q1", "BREAK"): "END OF Q1",
            ("BREAK", "Q2"): "Q2 STARTING",
            ("Q2", "BREAK"): "END OF Q2",
            ("BREAK", "Q3"): "Q3 STARTING",
            ("Q3", "FINISHED"): "END OF Q3",
            ("PRE", "Q1"): "Q1 STARTING",
        }

        prev_phase = None
        transition_start_t = None
        transition_msg = None
        transition_duration = 5.0  # seconds

        for frame in frames:
            qp = frame.get("qualifying_phase")
            if qp is None:
                continue

            current_phase = qp["current"]

            if prev_phase is not None and current_phase != prev_phase:
                key = (prev_phase, current_phase)
                msg = transition_messages.get(key)
                if msg:
                    transition_start_t = frame["t"]
                    transition_msg = msg

            # Set transition if within duration window
            if transition_start_t is not None and transition_msg is not None:
                age = frame["t"] - transition_start_t
                if 0 <= age <= transition_duration:
                    qp["transition"] = {"message": transition_msg, "age": age}
                else:
                    transition_msg = None
                    transition_start_t = None

            prev_phase = current_phase

    return frames
