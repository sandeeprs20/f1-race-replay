/**
 * Phase transition banner for qualifying sessions.
 * Shows "END OF Q1", "Q2 STARTING", etc. as a centered banner.
 */

import { drawRoundedRect, drawText, COLORS } from "../utils.js";

const TRANSITION_COLORS = {
    "Q1 STARTING": "#FFD700",
    "END OF Q1": "#FFD700",
    "Q2 STARTING": "#C0C0C8",
    "END OF Q2": "#C0C0C8",
    "Q3 STARTING": "#AA00FF",
    "END OF Q3": "#AA00FF",
};

export function drawPhaseTransition(ctx, frame, W, H) {
    const qt = frame.qualifyingTransition;
    if (!qt || !qt.message) return;

    const bannerW = 380;
    const bannerH = 50;
    const bannerX = W / 2 - bannerW / 2;
    const bannerY = 80;

    const bgColor = TRANSITION_COLORS[qt.message] || COLORS.F1_DARK_GRAY;
    drawRoundedRect(ctx, bannerX, bannerY, bannerW, bannerH, 6, bgColor);

    // Dark border for light backgrounds
    ctx.strokeStyle = "rgba(0,0,0,0.3)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.roundRect(bannerX, bannerY, bannerW, bannerH, 6);
    ctx.stroke();

    // Text color: dark for gold/silver, white for purple
    const textColor = (bgColor === "#AA00FF") ? COLORS.F1_WHITE : "#15151E";
    drawText(ctx, qt.message, W / 2, bannerY + bannerH / 2, {
        color: textColor, size: 18, bold: true, align: "center", baseline: "middle",
    });
}
