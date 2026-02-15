/**
 * Header panel for qualifying sessions.
 * Shows GP name, session type + year, session time, and Q1/Q2/Q3 phase pill.
 */

import { drawText, drawRoundedRect, COLORS } from "../utils.js";

const PHASE_COLORS = {
    Q1: "#FFD700",      // gold
    Q2: "#C0C0C8",      // silver
    Q3: "#AA00FF",      // purple
    BREAK: "#44444E",   // gray
    FINISHED: "#44444E",
    PRE: "#44444E",
};

export function drawQualifyingHeader(ctx, frame, state, manifest, W, H) {
    // GP name (top center, white)
    drawText(ctx, manifest.eventName, W / 2, 12, {
        color: COLORS.F1_WHITE, size: 18, bold: true, align: "center",
    });

    // Session type + year (red, below GP name)
    const yearStr = manifest.year ? ` - ${manifest.year}` : "";
    drawText(ctx, `${manifest.sessionName}${yearStr}`, W / 2, 36, {
        color: COLORS.F1_RED, size: 14, bold: true, align: "center",
    });

    // Session time (top left) - instead of lap counter
    const t = frame.t || 0;
    const minutes = Math.floor(t / 60);
    const seconds = Math.floor(t % 60);
    drawText(ctx, `Session Time: ${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`, 20, 12, {
        color: COLORS.F1_WHITE, size: 16, bold: true,
    });

    // Playback speed
    const speed = state.speed;
    drawText(ctx, `Playback: x${speed}`, 20, 34, {
        color: COLORS.F1_LIGHT_GRAY, size: 13,
    });

    // Q1/Q2/Q3 Phase pill (top-right area)
    const phase = frame.qualifyingPhase;
    if (phase) {
        const pillW = 70;
        const pillH = 26;
        const pillX = W - pillW - 20;
        const pillY = 10;

        const pillColor = PHASE_COLORS[phase] || PHASE_COLORS.PRE;
        drawRoundedRect(ctx, pillX, pillY, pillW, pillH, 4, pillColor);

        // Phase text
        const textColor = (phase === "Q3" || phase === "BREAK" || phase === "FINISHED" || phase === "PRE")
            ? COLORS.F1_WHITE : "#15151E";
        drawText(ctx, phase === "BREAK" ? "BREAK" : phase, pillX + pillW / 2, pillY + pillH / 2, {
            color: textColor, size: 13, bold: true, align: "center", baseline: "middle",
        });

        // Remaining time in current segment (below pill)
        const segments = manifest.qualifyingSegments;
        if (segments && phase !== "BREAK" && phase !== "FINISHED" && phase !== "PRE") {
            const seg = segments.find(s => s.name === phase);
            if (seg) {
                const remaining = Math.max(0, seg.end - t);
                const remMin = Math.floor(remaining / 60);
                const remSec = Math.floor(remaining % 60);
                drawText(ctx, `${String(remMin).padStart(2, "0")}:${String(remSec).padStart(2, "0")}`, pillX + pillW / 2, pillY + pillH + 4, {
                    color: COLORS.F1_LIGHT_GRAY, size: 11, align: "center",
                });
            }
        }
    }
}
