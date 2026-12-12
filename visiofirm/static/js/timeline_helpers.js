import { globals } from './video_globals.js';
import { formatTime } from './video_utils.js';
/** Width of one frame on the timeline at zoom 1: the frames span the canvas. */
function baseFrameWidth() {
    return globals.tlCanvas.width / (globals.frames.length - 1 || 1);
}
/** Index of the frame nearest a canvas x position. */
function nearestFrameIndex(mouseX) {
    const relativeX = (mouseX - globals.timelineOffset) / globals.timelineZoom;
    const frameWidth = baseFrameWidth();
    let closestIndex = 0;
    let minDist = Math.abs(relativeX);
    for (let i = 1; i < globals.frames.length; i++) {
        const dist = Math.abs(i * frameWidth - relativeX);
        if (dist < minDist) {
            minDist = dist;
            closestIndex = i;
        }
    }
    return closestIndex;
}
function clampTimelineOffset() {
    if (globals.frames.length === 0)
        return;
    const baseThumbWidth = baseFrameWidth();
    const contentWidth = baseThumbWidth * (globals.frames.length - 1) * globals.timelineZoom;
    const minOffset = Math.min(0, globals.tlCanvas.width - contentWidth);
    const maxOffset = 0;
    globals.timelineOffset = Math.min(Math.max(globals.timelineOffset, minOffset), maxOffset);
}
export function resizeTimelineCanvas() {
    const tlFrames = document.querySelector('.timeline-frames');
    if (!tlFrames || !globals.tlCanvas)
        return;
    globals.tlCanvas.width = tlFrames.clientWidth;
    globals.tlCanvas.height = tlFrames.clientHeight;
    globals.timelineVerticalOffset = 0;
    clampTimelineOffset();
    drawTimeline();
}
export function drawTimeline() {
    const ctx = globals.tlCtx;
    const canvas = globals.tlCanvas;
    if (!ctx)
        return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (globals.frames.length === 0 || !globals.currentVideo)
        return;
    const baseThumbWidth = baseFrameWidth();
    const fps = globals.fps || 30.0; // Fallback to global fps
    // Calculate pixels per second based on frame numbers
    const totalSeconds = globals.frames.length / fps;
    const pixelsPerSecond = (baseThumbWidth * globals.timelineZoom * (globals.frames.length - 1)) / totalSeconds;
    const framePixSpacing = pixelsPerSecond / fps;
    // Pick spacing for tick labels depending on zoom level & duration
    let labelStepSeconds;
    if (pixelsPerSecond < 3) {
        labelStepSeconds = 60; // Very zoomed out → label every 60s
    }
    else if (pixelsPerSecond < 10) {
        labelStepSeconds = 30;
    }
    else if (pixelsPerSecond < 30) {
        labelStepSeconds = 15;
    }
    else if (pixelsPerSecond < 60) {
        labelStepSeconds = 5;
    }
    else {
        labelStepSeconds = 1; // Only show per second
    }
    // Hierarchical tick levels: interval in seconds, color, width
    const tickLevels = [
        { interval: 60, color: '#333', width: 2 },
        { interval: 30, color: '#666', width: 1.5 },
        { interval: 15, color: '#999', width: 1 },
        { interval: 5, color: '#bbb', width: 1 },
        { interval: 1, color: '#ddd', width: 1 }
    ];
    const minPixSpacing = 50;
    const rowHeight = 12;
    const baseClassY = 10;
    const totalClassHeight = globals.nextRow * rowHeight;
    const perFrameTickLength = canvas.height * 0.8;
    const availableClassHeight = perFrameTickLength - baseClassY;
    let verticalOffset = globals.timelineVerticalOffset || 0;
    if (totalClassHeight > availableClassHeight) {
        const minVOffset = availableClassHeight - totalClassHeight;
        verticalOffset = Math.max(minVOffset, Math.min(0, verticalOffset));
    }
    else {
        verticalOffset = 0;
    }
    ctx.save();
    ctx.translate(globals.timelineOffset, 0);
    // Draw hierarchical interval ticks
    for (const level of tickLevels) {
        const pixelSpacing = level.interval * pixelsPerSecond;
        if (pixelSpacing < minPixSpacing)
            continue;
        let tickLength = canvas.height;
        if (level.interval < 30) {
            tickLength = canvas.height * 0.7;
        }
        if (level.interval < 5) {
            tickLength = canvas.height * 0.4;
        }
        ctx.strokeStyle = level.color;
        ctx.lineWidth = level.width;
        for (let t = 0; t <= totalSeconds; t += level.interval) {
            const frameIdx = Math.min(Math.round(t * fps), globals.frames.length - 1);
            const x = frameIdx * baseThumbWidth * globals.timelineZoom;
            ctx.beginPath();
            ctx.moveTo(x, 0);
            ctx.lineTo(x, tickLength);
            ctx.stroke();
        }
    }
    if (framePixSpacing >= 5) {
        ctx.strokeStyle = '#757575ff';
        ctx.lineWidth = 0.5;
        globals.frames.forEach((f, i) => {
            const x = i * baseThumbWidth * globals.timelineZoom;
            ctx.beginPath();
            ctx.moveTo(x, 0);
            ctx.lineTo(x, perFrameTickLength);
            ctx.stroke();
        });
    }
    // Draw subsampled indicators (always, for key frames)
    ctx.fillStyle = "#ffffffff";
    globals.frames.forEach((f, i) => {
        if (f.subsampled) {
            const x = i * baseThumbWidth * globals.timelineZoom;
            ctx.beginPath();
            ctx.arc(x, canvas.height - 8, 3, 0, 2 * Math.PI);
            ctx.fill();
        }
    });
    ctx.translate(0, verticalOffset);
    if (framePixSpacing < 2) {
        for (const [cls, row] of Object.entries(globals.classToRow)) {
            const color = globals.classColors[cls] || '#cccccc';
            ctx.fillStyle = color + '90';
            let currentStart = -1;
            for (let i = 0; i < globals.frames.length; i++) {
                const frameAnnos = globals.annotationMap[i] || [];
                const hasAnno = frameAnnos.some(anno => anno.label === cls);
                if (hasAnno) {
                    if (currentStart === -1) {
                        currentStart = i;
                    }
                }
                else {
                    if (currentStart !== -1) {
                        const xStart = currentStart * baseThumbWidth * globals.timelineZoom;
                        const width = (i - currentStart) * baseThumbWidth * globals.timelineZoom;
                        if (width > 1) {
                            const yTop = baseClassY + row * rowHeight - 6;
                            const height = rowHeight;
                            ctx.fillRect(xStart, yTop, width, height);
                        }
                        currentStart = -1;
                    }
                }
            }
            if (currentStart !== -1) {
                const i = globals.frames.length;
                const xStart = currentStart * baseThumbWidth * globals.timelineZoom;
                const width = (i - currentStart) * baseThumbWidth * globals.timelineZoom;
                if (width > 1) {
                    const yTop = baseClassY + row * rowHeight - 6;
                    const height = rowHeight;
                    ctx.fillRect(xStart, yTop, width, height);
                }
            }
        }
    }
    if (framePixSpacing >= 2) {
        globals.frames.forEach((f, i) => {
            const x = i * baseThumbWidth * globals.timelineZoom;
            const frameAnnos = globals.annotationMap[i] || [];
            const seenClasses = new Set();
            frameAnnos.forEach(anno => {
                const cls = anno.label;
                if (cls && globals.classToRow.hasOwnProperty(cls) && !seenClasses.has(cls)) {
                    seenClasses.add(cls);
                    const color = globals.classColors[cls] || '#cccccc';
                    ctx.fillStyle = color;
                    const y = baseClassY + globals.classToRow[cls] * rowHeight;
                    const s = 4;
                    ctx.beginPath();
                    ctx.moveTo(x, y - s);
                    ctx.lineTo(x - s, y);
                    ctx.lineTo(x, y + s);
                    ctx.lineTo(x + s, y);
                    ctx.closePath();
                    ctx.fill();
                }
            });
        });
    }
    ctx.translate(0, -verticalOffset);
    // Draw time labels
    ctx.fillStyle = "#000";
    ctx.font = "12px Arial";
    ctx.textBaseline = "bottom";
    for (let t = 0; t <= totalSeconds; t += labelStepSeconds) {
        const frameIdx = Math.min(Math.round(t * fps), globals.frames.length - 1);
        const x = frameIdx * baseThumbWidth * globals.timelineZoom;
        ctx.fillText(formatTime(t), x + 2, canvas.height - 5);
    }
    ctx.restore();
    // Horizontal class rows
    ctx.save();
    ctx.translate(0, verticalOffset);
    ctx.strokeStyle = "#6b6b6bff";
    for (let i = 1; i < globals.nextRow; i++) {
        const y = baseClassY + (i - 0.5) * rowHeight;
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(canvas.width, y);
        ctx.stroke();
    }
    ctx.restore();
    // Highlight selected region
    if (globals.isSelecting) {
        const minX = Math.min(globals.selectStartX, globals.selectEndX);
        const width = Math.abs(globals.selectStartX - globals.selectEndX);
        ctx.fillStyle = 'rgba(0, 128, 255, 0.2)';
        ctx.fillRect(minX, 0, width, canvas.height);
    }
    else if (globals.selectedRange) {
        const screenStart = globals.selectedRange.start * baseThumbWidth * globals.timelineZoom + globals.timelineOffset;
        const screenEnd = globals.selectedRange.end * baseThumbWidth * globals.timelineZoom + globals.timelineOffset;
        ctx.fillStyle = 'rgba(0, 128, 255, 0.2)';
        ctx.fillRect(screenStart, 0, screenEnd - screenStart, canvas.height);
    }
    updatePlayhead();
}
async function updateFrameFromMouse(mouseX, playFrame) {
    const closestIndex = nearestFrameIndex(mouseX);
    // Use frame_number for playFrame
    const frameNum = globals.frames[closestIndex] && (globals.frames[closestIndex].frame_number || closestIndex);
    if (Number.isFinite(frameNum))
        await playFrame(frameNum);
}
export function updatePlayhead() {
    if (!globals.currentVideo || !globals.playhead)
        return;
    const fps = globals.fps || 30.0;
    if (globals.frames.length < 2) {
        const contentWidth = globals.tlCanvas.width * globals.timelineZoom;
        const relative = (globals.currentVideo.currentTime / Math.max(0.0001, globals.currentVideo.duration)) * contentWidth;
        globals.playhead.style.left = (relative + globals.timelineOffset) + 'px';
        return;
    }
    const frameNum = Math.round(globals.currentVideo.currentTime * fps);
    const i = Math.min(frameNum, globals.frames.length - 1);
    const pos = (i * baseFrameWidth() * globals.timelineZoom) + globals.timelineOffset;
    globals.playhead.style.left = pos + 'px';
}
export function updateTimeDisplay() {
    if (!globals.currentVideo || !globals.currentTimeInput)
        return;
    const current = formatTime(globals.currentVideo.currentTime);
    const total = formatTime(globals.currentVideo.duration);
    globals.currentTimeInput.value = `${current} / ${total}`;
}
export async function goToFirstFrame(playFrame) {
    const frameNum = globals.frames.length > 0 ? globals.frames[0].frame_number : 0;
    await playFrame(frameNum);
    drawTimeline();
}
export async function goToLastFrame(playFrame) {
    const frameNum = globals.frames.length > 0 ? (globals.frames[globals.frames.length - 1].frame_number || globals.frames.length - 1) : globals.currentVideo.duration * (globals.fps || 30);
    await playFrame(frameNum);
    drawTimeline();
}
export async function goToPrevFrame(playFrame) {
    const currentFrame = Math.round(globals.currentVideo.currentTime * (globals.fps || 30.0));
    let prevFrame = 0;
    for (let i = globals.frames.length - 1; i >= 0; i--) {
        const fNum = globals.frames[i].frame_number || i;
        if (fNum < currentFrame) {
            prevFrame = fNum;
            break;
        }
    }
    await playFrame(prevFrame);
    drawTimeline();
}
export async function goToNextFrame(playFrame) {
    const fps = globals.fps || 30.0;
    const currentFrame = Math.round(globals.currentVideo.currentTime * fps);
    for (let i = 0; i < globals.frames.length; i++) {
        const fNum = globals.frames[i].frame_number || i;
        if (fNum > currentFrame) {
            await playFrame(fNum);
            drawTimeline();
            return;
        }
    }
    const lastFrame = (globals.frames.length - 1) || Math.round(globals.currentVideo.duration * fps);
    await playFrame(lastFrame);
    drawTimeline();
}
export function setupTimelineEventListeners(playFrame) {
    const canvas = globals.tlCanvas;
    if (!canvas)
        return;
    let lastDrawTime = 0;
    const drawThrottleMs = 16; // ~60 FPS
    let lastSeekTime = 0;
    const seekThrottleMs = 50;
    canvas.addEventListener('contextmenu', e => e.preventDefault());
    canvas.addEventListener('mousedown', e => {
        if (!globals.frames.length || !globals.currentVideo)
            return;
        const rect = canvas.getBoundingClientRect();
        const mouseX = e.clientX - rect.left;
        globals.mousedownX = mouseX; // Track for drag detection in click
        if (e.button === 2) {
            e.preventDefault();
            const now = Date.now();
            const dx = Math.abs(mouseX - globals.lastRightClickX);
            if (now - globals.lastRightClickTime < 300 && dx < 5) {
                // Double right click: deselect
                globals.selectedRange = null;
                drawTimeline();
            }
            else {
                // Single right click: start selecting
                globals.isSelecting = true;
                globals.selectStartX = mouseX;
            }
            globals.lastRightClickTime = now;
            globals.lastRightClickX = mouseX;
            return;
        }
        if (e.ctrlKey) {
            globals.isTimelineDragging = true;
            globals.lastTimelineX = e.clientX;
        }
        else if (e.button === 0) {
            // Left click: prepare for drag seek, but don't seek yet (let click/mousemove handle)
            globals.seekOnDrag = true;
        }
    });
    window.addEventListener('mouseup', () => {
        if (globals.isSelecting) {
            globals.isSelecting = false;
            const minX = Math.min(globals.selectStartX, globals.selectEndX);
            const maxX = Math.max(globals.selectStartX, globals.selectEndX);
            const frameWidth = baseFrameWidth();
            const rawStart = (minX - globals.timelineOffset) / (globals.timelineZoom * frameWidth);
            const rawEnd = (maxX - globals.timelineOffset) / (globals.timelineZoom * frameWidth);
            const lastIndex = globals.frames.length - 1;
            const frameStart = Math.max(0, Math.min(lastIndex, Math.floor(rawStart)));
            const frameEnd = Math.max(0, Math.min(lastIndex, Math.floor(rawEnd)));
            globals.selectedRange = frameStart <= frameEnd ? { start: frameStart, end: frameEnd } : null;
            drawTimeline();
        }
        globals.isTimelineDragging = false;
        globals.seekOnDrag = false;
    });
    window.addEventListener('mousemove', e => {
        if (!globals.frames.length || !globals.currentVideo)
            return;
        const rect = canvas.getBoundingClientRect();
        const mouseX = e.clientX - rect.left;
        if (globals.isTimelineDragging) {
            globals.timelineOffset += e.clientX - globals.lastTimelineX;
            globals.lastTimelineX = e.clientX;
            clampTimelineOffset();
        }
        const now = Date.now();
        if (globals.seekOnDrag && now - lastSeekTime > seekThrottleMs) {
            updateFrameFromMouse(mouseX, playFrame); // Fire-and-forget (no await)
            lastSeekTime = now;
        }
        if (globals.isSelecting) {
            globals.selectEndX = mouseX;
        }
        // Throttle drawTimeline during interactions
        if ((globals.isTimelineDragging || globals.seekOnDrag || globals.isSelecting)
            && now - lastDrawTime > drawThrottleMs) {
            drawTimeline();
            lastDrawTime = now;
        }
    });
    // Click handler: seek only if not dragged
    canvas.addEventListener('click', e => {
        if (e.ctrlKey || globals.frames.length === 0)
            return;
        const rect = canvas.getBoundingClientRect();
        const clickX = e.clientX - rect.left;
        if (Math.abs(clickX - globals.mousedownX) > 5)
            return; // Was a drag, ignore click
        updateFrameFromMouse(clickX, playFrame); // Fire-and-forget
    });
    canvas.addEventListener('wheel', e => {
        e.preventDefault();
        if (e.ctrlKey) {
            if (globals.frames.length === 0)
                return;
            const maxZoom = 50 / baseFrameWidth();
            const zoomFactor = e.deltaY < 0 ? 1.1 : (1 / 1.1);
            const oldZoom = globals.timelineZoom;
            const newZoom = Math.max(1, Math.min(maxZoom, oldZoom * zoomFactor));
            const rect = canvas.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            globals.timelineOffset -= (mouseX - globals.timelineOffset) * (newZoom / oldZoom - 1);
            globals.timelineZoom = newZoom;
            clampTimelineOffset();
        }
        else {
            const rowHeight = 12;
            const baseClassY = 10;
            const sensitivity = 3;
            const totalClassHeight = globals.nextRow * rowHeight;
            const availableClassHeight = canvas.height * 0.8 - baseClassY;
            globals.timelineVerticalOffset -= e.deltaY * sensitivity;
            if (totalClassHeight <= availableClassHeight) {
                globals.timelineVerticalOffset = 0;
            }
            else {
                const minOffset = availableClassHeight - totalClassHeight;
                globals.timelineVerticalOffset = Math.min(0, Math.max(minOffset, globals.timelineVerticalOffset));
            }
        }
        drawTimeline();
    });
    canvas.addEventListener('dblclick', () => {
        globals.timelineZoom = 1;
        globals.timelineOffset = 0;
        globals.timelineVerticalOffset = 0;
        drawTimeline();
    });
}
//# sourceMappingURL=timeline_helpers.js.map