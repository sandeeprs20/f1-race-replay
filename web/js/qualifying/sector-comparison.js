/**
 * Sector comparison chart for qualifying UI.
 * Horizontal bar chart comparing selected driver's sectors vs overall bests.
 */

import { drawF1Panel, drawText, COLORS } from "../utils.js";

/**
 * Draw sector comparison chart.
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} x - Panel X position
 * @param {number} y - Panel Y position
 * @param {number} w - Panel width
 * @param {number} h - Panel height
 * @param {Object} frame - Current frame data
 * @param {Object} state - QualifyingState instance
 * @param {Object} manifest - Session manifest with driverColors
 */
export function drawSectorComparison(ctx, x, y, w, h, frame, state, manifest) {
    if (!frame || h < 40) return;

    const drv = state.selectedDriver;
    const st = drv && frame.drivers ? frame.drivers[drv] : null;
    const overallBests = frame.overallBests || {};

    // Panel background
    drawF1Panel(ctx, x, y, w, h, { showRedAccent: true });

    // Title
    drawText(ctx, "SECTOR COMPARISON", x + 12, y + 8, {
        color: COLORS.F1_WHITE, size: 11, bold: true,
    });

    if (!st || (st.s1 == null && st.s2 == null && st.s3 == null)) {
        drawText(ctx, "No sector data", x + 12, y + h / 2, {
            color: COLORS.F1_GRAY, size: 11, baseline: "middle",
        });
        return;
    }

    const driverColor = manifest.driverColors[drv] || "#969696";
    const sectors = [
        { label: "S1", drvTime: st.s1, bestTime: overallBests.s1 },
        { label: "S2", drvTime: st.s2, bestTime: overallBests.s2 },
        { label: "S3", drvTime: st.s3, bestTime: overallBests.s3 },
    ];

    // Find max time for bar scaling
    let maxTime = 0;
    for (const s of sectors) {
        if (s.drvTime != null && s.drvTime > maxTime) maxTime = s.drvTime;
        if (s.bestTime != null && s.bestTime > maxTime) maxTime = s.bestTime;
    }
    if (maxTime === 0) maxTime = 1;

    const contentY = y + 26;
    const contentH = h - 36;
    const sectorH = Math.floor(contentH / 3);
    const barAreaX = x + 35;
    const barAreaW = w - 105; // Leave room for label + delta text
    const barH = Math.min(10, (sectorH - 8) / 2);

    for (let i = 0; i < sectors.length; i++) {
        const s = sectors[i];
        const rowY = contentY + i * sectorH;

        // Sector label
        drawText(ctx, s.label, x + 12, rowY + sectorH / 2 - 2, {
            color: COLORS.F1_LIGHT_GRAY, size: 11, bold: true, baseline: "middle",
        });

        if (s.drvTime == null) {
            drawText(ctx, "---", barAreaX, rowY + sectorH / 2 - 2, {
                color: COLORS.F1_GRAY, size: 10, baseline: "middle",
            });
            continue;
        }

        // Driver bar (top)
        const drvBarW = Math.max(4, (s.drvTime / maxTime) * barAreaW);
        const barY1 = rowY + (sectorH / 2) - barH - 1;
        ctx.fillStyle = driverColor;
        ctx.beginPath();
        ctx.roundRect(barAreaX, barY1, drvBarW, barH, 2);
        ctx.fill();

        // Driver time label
        drawText(ctx, s.drvTime.toFixed(3), barAreaX + drvBarW + 5, barY1 + barH / 2, {
            color: COLORS.F1_LIGHT_GRAY, size: 9, baseline: "middle",
        });

        // Best bar (bottom)
        if (s.bestTime != null) {
            const bestBarW = Math.max(4, (s.bestTime / maxTime) * barAreaW);
            const barY2 = rowY + (sectorH / 2) + 1;
            ctx.fillStyle = COLORS.FASTEST_PURPLE;
            ctx.beginPath();
            ctx.roundRect(barAreaX, barY2, bestBarW, barH, 2);
            ctx.fill();

            // Best time label
            drawText(ctx, s.bestTime.toFixed(3), barAreaX + bestBarW + 5, barY2 + barH / 2, {
                color: COLORS.F1_LIGHT_GRAY, size: 9, baseline: "middle",
            });

            // Delta text (right side)
            const delta = s.drvTime - s.bestTime;
            const isMatch = Math.abs(delta) < 0.001;
            const deltaText = isMatch ? "BEST" : `+${delta.toFixed(3)}`;
            const deltaColor = isMatch ? COLORS.FASTEST_PURPLE : COLORS.INTERVAL_YELLOW;

            drawText(ctx, deltaText, x + w - 10, rowY + sectorH / 2 - 2, {
                color: deltaColor, size: 10, bold: true, align: "right", baseline: "middle",
            });
        }

        // Separator line between sectors (not after last)
        if (i < 2) {
            const sepY = rowY + sectorH;
            ctx.beginPath();
            ctx.moveTo(x + 12, sepY);
            ctx.lineTo(x + w - 12, sepY);
            ctx.strokeStyle = COLORS.F1_GRAY;
            ctx.lineWidth = 0.5;
            ctx.stroke();
        }
    }

    // Legend at bottom
    const legendY = y + h - 14;
    // Driver color swatch
    ctx.fillStyle = driverColor;
    ctx.fillRect(x + 12, legendY, 10, 8);
    drawText(ctx, drv, x + 26, legendY, {
        color: COLORS.F1_LIGHT_GRAY, size: 9,
    });
    // Best color swatch
    ctx.fillStyle = COLORS.FASTEST_PURPLE;
    ctx.fillRect(x + 65, legendY, 10, 8);
    drawText(ctx, "BEST", x + 79, legendY, {
        color: COLORS.F1_LIGHT_GRAY, size: 9,
    });
}
