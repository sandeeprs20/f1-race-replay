/**
 * Progress bar with pixel car playhead (bottom center).
 * Supports segmented Q1/Q2/Q3 display for qualifying sessions.
 */

import { COLORS, drawText } from "../utils.js";

const BAR_W_RATIO = 0.5;  // 50% of screen width
const BAR_H = 8;
const CAR_SIZE = 40;

const SEGMENT_COLORS = {
    Q1: "rgba(255,215,0,0.15)",
    Q2: "rgba(192,192,200,0.15)",
    Q3: "rgba(170,0,255,0.15)",
};

// Export for click detection
export let progressBarRect = null;

export function drawProgressBar(ctx, state, images, W, H, manifest) {
    const barW = Math.max(400, W * BAR_W_RATIO);
    const barX = (W - barW) / 2;
    const barY = H - 35;

    // Background
    ctx.fillStyle = COLORS.F1_DARK_GRAY;
    ctx.fillRect(barX, barY, barW, BAR_H);

    // Draw qualifying segment backgrounds if available
    const segments = manifest && manifest.qualifyingSegments;
    if (segments && segments.length > 0) {
        for (const seg of segments) {
            const segX = barX + seg.startFraction * barW;
            const segW = (seg.endFraction - seg.startFraction) * barW;
            ctx.fillStyle = SEGMENT_COLORS[seg.name] || "rgba(255,255,255,0.05)";
            ctx.fillRect(segX, barY, segW, BAR_H);
        }

        // Draw white divider lines between segments
        for (let i = 0; i < segments.length - 1; i++) {
            const divX = barX + segments[i].endFraction * barW;
            ctx.strokeStyle = "rgba(255,255,255,0.5)";
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(divX, barY - 2);
            ctx.lineTo(divX, barY + BAR_H + 2);
            ctx.stroke();
        }

        // Draw Q1/Q2/Q3 labels below the bar
        for (const seg of segments) {
            const labelX = barX + ((seg.startFraction + seg.endFraction) / 2) * barW;
            drawText(ctx, seg.name, labelX, barY + BAR_H + 3, {
                color: COLORS.F1_LIGHT_GRAY, size: 9, align: "center",
            });
        }
    }

    // Progress fill (on top of segments)
    const progress = state.frameIdx / Math.max(state.totalFrames - 1, 1);
    const fillW = progress * barW;

    if (fillW > 0) {
        ctx.fillStyle = COLORS.F1_RED;
        ctx.fillRect(barX, barY, fillW, BAR_H);
    }

    // Border
    ctx.strokeStyle = COLORS.F1_GRAY;
    ctx.lineWidth = 1;
    ctx.strokeRect(barX, barY, barW, BAR_H);

    // Pixel car playhead
    const carImg = images["pixel_car"];
    if (carImg) {
        const aspect = carImg.width / carImg.height;
        const carH = CAR_SIZE;
        const carW = carH * aspect;
        const carX = barX + fillW - carW / 2;
        const carY = barY - carH - 2;
        ctx.drawImage(carImg, carX, carY, carW, carH);
    }

    // Store rect for click detection (include car area)
    progressBarRect = {
        x: barX,
        y: barY - CAR_SIZE - 10,
        w: barW,
        h: BAR_H + CAR_SIZE + 20,
        barX, barW,
    };
}
