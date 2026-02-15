import argparse
import numpy as np
import arcade

from src.telemetry import extract_driver_telemetry
from src.replay_clock import build_global_timeline, resample_all_drivers
from src.frames import build_frames
from src.cache import load_replay_cache, save_replay_cache
from src.track import (
    get_reference_track_xy,
    compute_bounds,
    build_world_to_screen_transform,
)
from src.arcade_replay import F1ReplayWindow
from src.f1_data import (
    enable_cache,
    load_session,
    get_session_info,
    get_driver_status,
    extract_race_control_messages,
    extract_sector_times,
    extract_pit_stops,
    extract_qualifying_results,
    extract_qualifying_segments,
)
from src.team_colors import build_driver_colors
from src.web_export import export_for_web


def run_analysis_mode(args):
    """
    Run tyre degradation analysis mode.

    Loads session data, trains ML model, and launches analysis UI.
    """
    from src.ml.feature_engineering import extract_tyre_features
    from src.ml.tyre_degradation import TyreDegradationModel
    from src.analysis.analysis_window import TyreAnalysisWindow

    cache_dir = enable_cache(".fastf1-cache")
    print(f"FastF1 cache enabled: {cache_dir}")

    print(f"\nLoading session: {args.year} R{args.round} {args.session}")
    session = load_session(
        args.year, args.round, args.session, force_reload=args.force
    )
    info = get_session_info(session)

    print(f"\n=== SESSION LOADED ===")
    print(f"Event:   {info.event_name}")
    print(f"Session: {info.session_name}")
    print(f"Circuit: {info.circuit_name}")
    print(f"Drivers ({len(info.drivers)}): {', '.join(info.drivers)}")

    # Extract features for ML
    print("\nExtracting tyre features...")
    features_df = extract_tyre_features(session)
    print(f"  Extracted {len(features_df)} lap records")
    print(f"  Valid laps: {len(features_df[features_df['is_valid']])}")
    print(f"  Compounds: {features_df['compound'].unique().tolist()}")

    if features_df.empty:
        print("Error: No features extracted. Cannot run analysis.")
        return

    # Train model
    print("\nTraining tyre degradation model...")
    model = TyreDegradationModel()
    stats = model.train(features_df)

    if "error" in stats:
        print(f"Warning: Model training issue - {stats['error']}")
    else:
        print(f"  Training samples: {stats['n_samples']}")
        print(f"  Train R²: {stats['train_r2']:.3f}")
        print(f"  Validation R²: {stats['val_r2']:.3f}")
        print(f"  Validation RMSE: {stats['val_rmse']:.3f}s")

    # Launch analysis UI
    print("\nLaunching Tyre Analysis UI...")
    window = TyreAnalysisWindow(
        session=session,
        features_df=features_df,
        model=model,
        session_info=info,
        width=1200,
        height=800,
    )
    arcade.run()


def build_tyre_map(session):
    """
    Build tyre map:
      tyre_map[driver_code][lap_number] = compound string
    Uses FastF1 laps columns: 'LapNumber' and 'Compound' (when available).
    """
    tyre_map = {}

    try:
        laps = session.laps
        if laps is None or laps.empty:
            return tyre_map

        # Expect columns: Driver, LapNumber, Compound
        for _, row in laps.iterrows():
            drv = row.get("Driver", None)
            lap_no = row.get("LapNumber", None)
            comp = row.get("Compound", None)

            if drv is None or lap_no is None:
                continue

            try:
                lap_i = int(lap_no)
            except Exception:
                continue

            tyre_map.setdefault(str(drv), {})[lap_i] = (
                None if comp is None else str(comp)
            )
    except Exception:
        return tyre_map

    return tyre_map


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--year", type=int, default=2024)
    parser.add_argument("--round", type=int, default=1)
    parser.add_argument("--session", type=str, default="Q")

    parser.add_argument("--force", action="store_true")
    parser.add_argument("--fps", type=int, default=25)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--fullscreen", action="store_true", help="Start in fullscreen mode")
    parser.add_argument("--analysis", action="store_true", help="Open tyre analysis UI instead of replay")
    parser.add_argument("--export-web", action="store_true", help="Export replay data as JSON for web frontend")

    args = parser.parse_args()

    # If analysis mode, run separate analysis flow
    if args.analysis:
        run_analysis_mode(args)
        return

    cache_dir = enable_cache(".fastf1-cache")
    print(f"FastF1 cache enabled: {cache_dir}")

    # Try computed replay cache first
    cached = None
    if not args.refresh:
        cached = load_replay_cache(args.year, args.round, args.session, args.fps)

    session = None
    info = None
    timeline = None
    frames = None

    if cached is not None:
        print("\nCache hit! Loaded replay from computed_data.")
        print("Cache meta:", cached.meta)

        timeline = cached.timeline
        frames = cached.frames

        print("\n=== CACHED REPLAY SUMMARY ===")
        print(f"Frames: {len(frames)} at {args.fps} FPS")
        print(f"Duration: {timeline[-1]:.2f} seconds")

        # Need session for track + tyre map (FastF1 cache makes this fast)
        session = load_session(args.year, args.round, args.session, force_reload=False)
        info = get_session_info(session)

    else:
        print("\nCache miss (or --refresh). Computing replay...")

        session = load_session(
            args.year, args.round, args.session, force_reload=args.force
        )
        info = get_session_info(session)

        print("\n=== SESSION LOADED ===")
        print(f"Event:   {info.event_name}")
        print(f"Session: {info.session_name}")
        print(f"Circuit: {info.circuit_name}")
        print(f"Drivers ({len(info.drivers)}): {', '.join(info.drivers)}")
        print(f"Laps loaded: {len(session.laps)}")

        telemetry = extract_driver_telemetry(session)
        print(f"\nTelemetry extracted for {len(telemetry)} drivers")

        # Build timeline + resample
        timeline, t0, t1 = build_global_timeline(telemetry, fps=args.fps)

        if len(timeline) == 0:
            raise ValueError(
                "Timeline is empty. Fix replay_clock.build_global_timeline to use min(starts) and max(ends)."
            )

        resampled = resample_all_drivers(telemetry, timeline, t0)

        # Lap length estimate (best effort)
        try:
            example_lap = session.laps.pick_fastest()
            tel = example_lap.get_telemetry()
            lap_length = float(tel["Distance"].max())
        except Exception:
            any_drv = next(iter(resampled.keys()))
            lap_length = float(np.max(resampled[any_drv]["distance"]))

        print("\n=== REPLAY CLOCK BUILT ===")
        print(f"Timeline frames: {len(timeline)} at {args.fps} FPS")
        print(f"Replay duration: {timeline[-1]:.2f} seconds")
        print(f"Lap length estimate: {lap_length:.2f} m")

        tyre_map = build_tyre_map(session)

        # Get weather data
        weather_data = None
        try:
            if hasattr(session, "weather_data") and not session.weather_data.empty:
                weather_data = session.weather_data
        except Exception:
            pass

        # Extract race control messages (flags, safety car, penalties, etc.)
        print("\nExtracting race control messages...")
        race_control = extract_race_control_messages(session)
        print(f"  Track status events: {len(race_control.get('track_status', []))}")
        print(f"  Blue flags: {len(race_control.get('blue_flags', []))}")
        print(f"  Penalties: {len(race_control.get('penalties', []))}")
        print(f"  Track limits: {len(race_control.get('track_limits', []))}")

        # Extract sector times
        print("\nExtracting sector times...")
        sector_data = extract_sector_times(session)
        driver_sectors, overall_bests = sector_data
        print(f"  Drivers with sector data: {len(driver_sectors)}")
        if overall_bests.get("lap"):
            print(f"  Fastest lap: {overall_bests['fastest_driver']} - {overall_bests['lap']:.3f}s (Lap {overall_bests['fastest_lap_num']})")

        # Extract pit stop data
        print("\nExtracting pit stop data...")
        pit_data = extract_pit_stops(session)
        print(f"  Pit stops: {len(pit_data.get('pit_stops', []))}")
        print(f"  Top speeds recorded: {len(pit_data.get('top_speeds', []))}")

        # Extract qualifying results (official positions with Q1/Q2/Q3 segment data)
        quali_results = None
        quali_segments = None
        if args.session in ("Q", "SQ"):
            print("\nExtracting qualifying results...")
            quali_results = extract_qualifying_results(session)
            if quali_results:
                print(f"  Official qualifying results for {len(quali_results)} drivers")
            else:
                print("  No qualifying results available, will use best-time ordering")

            print("\nExtracting qualifying segments...")
            quali_segments = extract_qualifying_segments(session, t0)
            if quali_segments.get("segments"):
                for seg in quali_segments["segments"]:
                    print(f"  {seg['name']}: {seg['start']:.1f}s - {seg['end']:.1f}s")
                for seg_name, elim in quali_segments.get("eliminated", {}).items():
                    print(f"  Eliminated in {seg_name}: {', '.join(elim)}")
            else:
                print("  No segment data available")

        frames = build_frames(
            resampled,
            timeline,
            lap_length,
            tyre_map=tyre_map,
            weather_data=weather_data,
            race_control=race_control,
            sector_data=sector_data,
            pit_data=pit_data,
            t0=t0,
            session_type=args.session,
            qualifying_results=quali_results,
            qualifying_segments=quali_segments,
            total_laps=info.total_laps,
        )

        print("\n=== FRAMES BUILT ===")
        print(f"Total frames: {len(frames)}")

        meta = {
            "year": args.year,
            "round": args.round,
            "session": args.session,
            "fps": args.fps,
            "event_name": info.event_name,
            "session_name": info.session_name,
            "circuit_name": info.circuit_name,
            "drivers": info.drivers,
        }

        cache_path = save_replay_cache(
            args.year, args.round, args.session, args.fps, meta, timeline, frames
        )
        print(f"\nSaved replay cache to: {cache_path}")

    # Track geometry
    x_track, y_track, _speed_track = get_reference_track_xy(session)
    xmin, xmax, ymin, ymax = compute_bounds(x_track, y_track, pad=50.0)

    driver_colors = build_driver_colors(frames[0]["drivers"].keys())

    # Extract pit data for UI (need to do this even on cache hit)
    pit_data = extract_pit_stops(session)

    # Web export mode
    if args.export_web:
        # Extract qualifying data for web export (even on cache hit)
        quali_segments_export = None
        quali_results_export = None
        if args.session in ("Q", "SQ"):
            quali_results_export = extract_qualifying_results(session)
            # Compute t0 from session for segment extraction
            try:
                telem = extract_driver_telemetry(session)
                _, t0_val, _ = build_global_timeline(telem, fps=args.fps)
            except Exception:
                t0_val = 0.0
            quali_segments_export = extract_qualifying_segments(session, t0_val)

        export_for_web(
            frames=frames,
            track_x=x_track,
            track_y=y_track,
            driver_colors=driver_colors,
            session_info=info,
            fps=args.fps,
            pit_data=pit_data,
            qualifying_segments=quali_segments_export,
            qualifying_results=quali_results_export,
        )
        return

    # Use larger window size (close to fullscreen)
    screen_w, screen_h = 1400, 700

    scale, tx, ty = build_world_to_screen_transform(
        xmin, xmax, ymin, ymax, screen_w, screen_h
    )

    # Get driver finishing status (Finished, Retired, DNF, etc.)
    driver_status = get_driver_status(session)
    print(f"Driver status: {driver_status}")

    window = F1ReplayWindow(
        frames=frames,
        track_xy=(x_track, y_track),
        transform=(scale, tx, ty),
        driver_colors=driver_colors,
        fps=args.fps,
        width=screen_w,
        height=screen_h,
        title=f"F1 Replay {args.year} R{args.round:02d} {args.session}",
        race_info=info.event_name,
        session_info=info.session_name,
        total_laps=info.total_laps,
        driver_status=driver_status,
        fullscreen=args.fullscreen,
        pit_data=pit_data,
        session_type=args.session,
    )

    arcade.run()


if __name__ == "__main__":
    main()
