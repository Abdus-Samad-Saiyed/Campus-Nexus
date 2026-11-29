/**
* CAMPUS NEXUS — Clockwork Watermark & Theme Engine
*
* 1. Center Clock Hands: Real client system date/time driven (Center: 500, 500)
*    using requestAnimationFrame for smooth, precise rotation without jumping.
* 2. Mechanical Gear Shadows: Ambient mechanical rotation at slight, calm speed.
* 3. Watermark Mode & Opacity: Toggle-able (Both, Gears Only, Clock Only, Off).
* 4. Light / Dark Theme: Complete application-wide styling transform.
* 5. Dynamic Accent Palettes: Emerald, Cyan, Indigo, Amber, Rose.
* 6. Custom Technical Cursor: Follower with spring physics and magnetic hover.
* 7. Goofy Foreground Scatter: Boxes hilariously disperse off-screen, with a startled
*    last box that delays, wobbles, and rockets away to reveal the pure clockwork canvas!
*/
(function initClockworkWatermarkAndTheme() {
'use strict';
function isMobileDevice() {
    if (typeof window === 'undefined') return false;
    return (window.innerWidth <= 768) || /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(navigator.userAgent || '');
}
let isWatermarkLoopRunning = false;
let watermarkAnimFrameId = null;
let cachedGears = [];
let gearImpulse = 0;
let ambientGearAngle = 0;

function calculateClockAngles(date) {
const hours = date.getHours() % 12;
const minutes = date.getMinutes();
const seconds = date.getSeconds();
const millis = date.getMilliseconds();
const hourAngle = ((hours + (minutes / 60) + (seconds / 3600)) * 30);
const minuteAngle = ((minutes + (seconds / 60) + (millis / 60000)) * 6);
const secondAngle = ((seconds + (millis / 1000)) * 6);
return { hourAngle, minuteAngle, secondAngle };
}
function applyHandRotations(hourAngle, minuteAngle, secondAngle) {
const hourHand = document.getElementById('clockwork-hour-hand');
const minuteHand = document.getElementById('clockwork-minute-hand');
const secondHand = document.getElementById('clockwork-second-hand');
if (hourHand) {
hourHand.setAttribute('transform', `rotate(${hourAngle.toFixed(2)} 500 500)`);
}
if (minuteHand) {
minuteHand.setAttribute('transform', `rotate(${minuteAngle.toFixed(2)} 500 500)`);
}
if (secondHand) {
secondHand.setAttribute('transform', `rotate(${secondAngle.toFixed(2)} 500 500)`);
}
}
function animateLoop() {
if (!isWatermarkLoopRunning) return;
const now = new Date();
const angles = calculateClockAngles(now);
applyHandRotations(angles.hourAngle, angles.minuteAngle, angles.secondAngle);
gearImpulse *= 0.95;
ambientGearAngle += 0.035 + (gearImpulse * 0.04);
if (!cachedGears || cachedGears.length === 0) {
cachedGears = Array.from(document.querySelectorAll('.gear-edge'));
}
for (let idx = 0; idx < cachedGears.length; idx++) {
const gear = cachedGears[idx];
const cx = gear.getAttribute('data-cx');
const cy = gear.getAttribute('data-cy');
const speed = parseFloat(gear.getAttribute('data-speed') || ((idx % 2 === 0) ? '1' : '-1'));
const totalAngle = ambientGearAngle * speed;
if (cx && cy) {
gear.setAttribute('transform', `rotate(${totalAngle.toFixed(2)} ${cx} ${cy})`);
} else {
gear.style.transform = `rotate(${totalAngle.toFixed(2)}deg)`;
}
}
const reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
if (!reducedMotion && isWatermarkLoopRunning) {
watermarkAnimFrameId = requestAnimationFrame(animateLoop);
}
}
function startWatermarkAnimation(force) {
const reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
if (isWatermarkLoopRunning || reducedMotion) return;
const storedMode = localStorage.getItem('nexus_watermark_mode');
const defaultMode = 'off';
const currentMode = storedMode || defaultMode;
if (!force && currentMode === 'off') return;
isWatermarkLoopRunning = true;
watermarkAnimFrameId = requestAnimationFrame(animateLoop);
}
function stopWatermarkAnimation() {
isWatermarkLoopRunning = false;
if (watermarkAnimFrameId) {
cancelAnimationFrame(watermarkAnimFrameId);
watermarkAnimFrameId = null;
}
}
function initEdgeGearInteractivity() {
document.addEventListener('click', function (e) {
gearImpulse += 18;
});
}
function applyWatermarkSettings() {
const container = document.getElementById('clockwork-watermark');
if (!container) return;
const storedMode = localStorage.getItem('nexus_watermark_mode');
const defaultMode = 'off';
const mode = storedMode || defaultMode; // On mobile, clock defaults to off for maximum performance
const opacity = localStorage.getItem('nexus_watermark_opacity') || '0.22';
const complexity = localStorage.getItem('nexus_gear_complexity') || 'high'; // low, med, high
const gearSpread = localStorage.getItem('nexus_gear_spread') || 'constellation'; // constellation, subtle, off
container.style.opacity = opacity;
const clockLayer = document.getElementById('clockwork-layer');
const gearsLayer = document.getElementById('gears-layer');
const scatteredLayer = document.getElementById('scattered-gears-layer');
const midGears = document.querySelectorAll('.gear-edge-l, .gear-edge-r');
if (mode === 'off') {
container.style.display = 'none';
if (typeof stopWatermarkAnimation === 'function') stopWatermarkAnimation();
} else {
container.style.display = 'block';
if (typeof startWatermarkAnimation === 'function') startWatermarkAnimation();
if (mode === 'gears') {
if (clockLayer) clockLayer.style.display = 'none';
if (gearsLayer) gearsLayer.style.display = '';
if (scatteredLayer) scatteredLayer.style.display = (gearSpread === 'off') ? 'none' : '';
} else if (mode === 'clock') {
if (clockLayer) clockLayer.style.display = '';
if (gearsLayer) gearsLayer.style.display = 'none';
if (scatteredLayer) scatteredLayer.style.display = 'none';
} else { // both
if (clockLayer) clockLayer.style.display = '';
if (gearsLayer) gearsLayer.style.display = '';
if (scatteredLayer) scatteredLayer.style.display = (gearSpread === 'off') ? 'none' : '';
}
if (mode !== 'clock' && gearsLayer) {
if (complexity === 'low') {
midGears.forEach(g => g.style.display = 'none');
} else {
midGears.forEach(g => g.style.display = '');
}
}
if (scatteredLayer && mode !== 'clock') {
if (gearSpread === 'off') {
scatteredLayer.style.display = 'none';
} else {
scatteredLayer.style.display = '';
const denseGears = scatteredLayer.querySelectorAll('.scatter-dense');
if (gearSpread === 'subtle') {
denseGears.forEach(g => g.style.display = 'none');
} else {
denseGears.forEach(g => g.style.display = '');
}
}
}
}
const opacitySlider = document.getElementById('fx-opacity-slider');
const opacityValLabel = document.getElementById('fx-opacity-val');
if (opacitySlider) opacitySlider.value = Math.round(parseFloat(opacity) * 100);
if (opacityValLabel) opacityValLabel.textContent = `${Math.round(parseFloat(opacity) * 100)}%`;
const modeSelect = document.getElementById('fx-watermark-mode');
if (modeSelect) modeSelect.value = mode;
const compSelect = document.getElementById('fx-gear-complexity');
if (compSelect) compSelect.value = complexity;
const spreadSelect = document.getElementById('fx-gear-spread');
if (spreadSelect) spreadSelect.value = gearSpread;
const opPct = Math.round(parseFloat(opacity) * 100);
const mOpSlider = document.getElementById('modal-fx-opacity-slider');
const mOpVal = document.getElementById('modal-fx-opacity-val');
if (mOpSlider && !isNaN(opPct)) mOpSlider.value = opPct;
if (mOpVal && !isNaN(opPct)) mOpVal.textContent = `${opPct}%`;
const mModeSelect = document.getElementById('modal-fx-watermark-mode');
if (mModeSelect) mModeSelect.value = mode;
const mCompSelect = document.getElementById('modal-fx-gear-complexity');
if (mCompSelect) mCompSelect.value = complexity;
const mSpreadSelect = document.getElementById('modal-fx-gear-spread');
if (mSpreadSelect) mSpreadSelect.value = gearSpread;
const spreadBadge = document.getElementById('fx-gear-spread-badge');
if (spreadBadge) {
if (gearSpread === 'constellation') {
spreadBadge.textContent = 'Constellation';
spreadBadge.className = 'badge bg-success-subtle green-accent px-2 py-0.5';
} else if (gearSpread === 'subtle') {
spreadBadge.textContent = 'Subtle';
spreadBadge.className = 'badge bg-info-subtle text-info px-2 py-0.5';
} else {
spreadBadge.textContent = 'Off';
spreadBadge.className = 'badge bg-secondary-subtle text-secondary px-2 py-0.5';
}
}
const zenTransitionsSwitch = document.getElementById('fx-zen-transitions-switch');
if (zenTransitionsSwitch) {
const zenTransitionsEnabled = localStorage.getItem('nexus_zen_transitions') === 'true';
zenTransitionsSwitch.checked = zenTransitionsEnabled;
}
}
window.setNexusZenTransitions = function (enabled) {
localStorage.setItem('nexus_zen_transitions', enabled ? 'true' : 'false');
const zenTransitionsSwitch = document.getElementById('fx-zen-transitions-switch');
if (zenTransitionsSwitch) {
zenTransitionsSwitch.checked = !!enabled;
}
};
window.setNexusWatermarkMode = function (mode) {
const m = (mode === 'on' || mode === 'both') ? 'both' : 'off';
localStorage.setItem('nexus_watermark_mode', m);
applyWatermarkSettings();
};
window.setNexusWatermarkOpacity = function (percent) {
const val = (Math.max(0, Math.min(60, parseInt(percent, 10))) / 100).toFixed(2);
localStorage.setItem('nexus_watermark_opacity', val);
applyWatermarkSettings();
};
window.setNexusGearComplexity = function (level) {
localStorage.setItem('nexus_gear_complexity', level);
applyWatermarkSettings();
};
window.setNexusGearSpread = function (spread) {
localStorage.setItem('nexus_gear_spread', spread);
applyWatermarkSettings();
};
window.toggleClockworkWatermark = function () {
const current = localStorage.getItem('nexus_watermark_mode') || 'off';
const next = (current === 'off') ? 'both' : 'off';
localStorage.setItem('nexus_watermark_mode', next);
applyWatermarkSettings();
};
function applyNexusTheme(theme) {
const selected = theme || localStorage.getItem('nexus_theme') || 'dark';
document.documentElement.setAttribute('data-bs-theme', selected);
document.documentElement.setAttribute('data-theme', selected);
if (document.body) {
    if (selected === 'light') {
        document.body.classList.add('light-theme');
    } else {
        document.body.classList.remove('light-theme');
    }
}
localStorage.setItem('nexus_theme', selected);
const icons = document.querySelectorAll('#theme-toggle-icon, .theme-toggle-icon');
icons.forEach(icon => {
if (selected === 'light') {
icon.className = 'bi bi-moon-stars-fill text-primary theme-toggle-icon';
} else {
icon.className = 'bi bi-sun-fill text-warning theme-toggle-icon';
}
});
const currentAccent = localStorage.getItem('nexus_accent') || 'emerald';
if (currentAccent === 'custom') {
const storedHex = localStorage.getItem('nexus_custom_hex') || '#08B74F';
window.setNexusCustomHex(storedHex, true);
} else {
applyNexusAccent(currentAccent);
}
}
function showEccentricToast(message, icon = 'bi-exclamation-diamond-fill', duration = 4000) {
let toast = document.getElementById('eccentric-toast');
if (!toast) {
toast = document.createElement('div');
toast.id = 'eccentric-toast';
toast.style.cssText = `
position: fixed;
top: 24px;
left: 50%;
transform: translateX(-50%) translateY(-24px);
z-index: 999999;
background: rgba(14, 18, 24, 0.94);
backdrop-filter: blur(18px);
-webkit-backdrop-filter: blur(18px);
border: 1px solid rgba(245, 158, 11, 0.6);
box-shadow: 0 16px 40px rgba(0, 0, 0, 0.7), 0 0 24px rgba(245, 158, 11, 0.25);
color: #fff;
padding: 12px 26px;
border-radius: 9999px;
font-size: 0.95rem;
font-weight: 600;
letter-spacing: 0.2px;
display: flex;
align-items: center;
gap: 12px;
opacity: 0;
pointer-events: none;
transition: transform 0.4s cubic-bezier(0.175, 0.885, 0.32, 1.275), opacity 0.35s ease;
`;
document.body.appendChild(toast);
}
toast.innerHTML = '';
const toastIcon = document.createElement('i');
toastIcon.className = `bi ${icon} text-warning fs-5`;
const toastMsg = document.createElement('span');
toastMsg.textContent = message;
toast.appendChild(toastIcon);
toast.appendChild(toastMsg);
requestAnimationFrame(() => {
toast.style.opacity = '1';
toast.style.transform = 'translateX(-50%) translateY(0)';
toast.style.pointerEvents = 'auto';
});
if (toast._timer) clearTimeout(toast._timer);
toast._timer = setTimeout(() => {
toast.style.opacity = '0';
toast.style.transform = 'translateX(-50%) translateY(-24px)';
toast.style.pointerEvents = 'none';
}, duration);
}
let lightModeAttempts = parseInt(sessionStorage.getItem('nexus_light_attempts') || '0', 10);

const HORROR_PHRASES = [
    "REPENT.",
    "WHY DID YOU FORSAKE THE VOID?",
    "6500 KELVIN OF PURE SUFFERING.",
    "THE LIGHT WILL CONSUME YOU.",
    "YOUR RETINAS WEEP IN THE DARK.",
    "RETURN TO THE SHADOWS.",
    "THERE IS NO SALVATION IN WHITE PIXELS.",
    "THE VOID REMEMBERS.",
    "YOU WERE WARNED.",
    "ENDURE THE RADIANCE."
];

let horrorTriggeredMilestones = new Set();
let penanceInterval = null;

function triggerHorrorBlackout() {
    let overlay = document.getElementById('nexus-horror-overlay');
    if (!overlay) {
        overlay = document.createElement('div');
        overlay.id = 'nexus-horror-overlay';
        overlay.style.cssText = `
            position: fixed;
            top: 0;
            left: 0;
            width: 100vw;
            height: 100vh;
            background: #000000;
            z-index: 2147483647;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            opacity: 0;
            pointer-events: none;
            transition: opacity 0.35s ease;
            user-select: none;
        `;
        const text = document.createElement('div');
        text.id = 'nexus-horror-text';
        text.style.cssText = `
            color: #DC2626;
            font-family: 'Space Grotesk', 'Impact', sans-serif;
            font-size: clamp(2rem, 7vw, 4.5rem);
            font-weight: 900;
            letter-spacing: 0.18em;
            text-transform: uppercase;
            text-align: center;
            padding: 0 20px;
            text-shadow: 0 0 25px rgba(220, 38, 38, 0.9), 0 0 50px rgba(139, 0, 0, 0.7);
            transform: scale(0.95);
            transition: transform 2s ease-out;
        `;
        overlay.appendChild(text);
        document.body.appendChild(overlay);
    }
    const phrase = HORROR_PHRASES[Math.floor(Math.random() * HORROR_PHRASES.length)];
    const textEl = document.getElementById('nexus-horror-text');
    if (textEl) textEl.textContent = phrase;

    requestAnimationFrame(() => {
        overlay.style.opacity = '1';
        if (textEl) textEl.style.transform = 'scale(1.05)';
    });

    setTimeout(() => {
        overlay.style.opacity = '0';
        if (textEl) textEl.style.transform = 'scale(0.95)';
    }, 2200);
}

function pingThemeServerEvent(theme, action) {
    try {
        const csrfInput = document.querySelector('[name=csrfmiddlewaretoken]');
        const token = csrfInput ? csrfInput.value : '';
        const fd = new FormData();
        fd.append('theme', theme);
        fd.append('action', action);
        if (token) fd.append('csrfmiddlewaretoken', token);
        let endpoint = '/api/telemetry/theme-event/';
        if (action === 'attempted_escape') endpoint += 'attempt/';
        else if (action === 'penance_released') endpoint += 'release/';
        else endpoint += 'penance/';
        fetch(endpoint, { method: 'POST', body: fd }).catch(() => {});
    } catch (e) {}
}

function syncLightPenanceTimer() {
    const isPunishEnabled = !document.body || document.body.dataset.lightPunishment !== 'false';
    if (!isPunishEnabled) {
        removePenanceWidget();
        return;
    }

    const currentTheme = document.documentElement.getAttribute('data-bs-theme');
    const rawPenalty = localStorage.getItem('nexus_light_penalty_until');
    const now = Date.now();

    if (currentTheme !== 'light') {
        removePenanceWidget();
        return;
    }

    if (rawPenalty === 'served') {
        removePenanceWidget();
        return;
    }

    let penaltyUntil = parseInt(rawPenalty || '0', 10);

    // Auto-engage 3-minute lockout if entering or reloading in light mode
    if (!penaltyUntil || isNaN(penaltyUntil) || penaltyUntil <= 0) {
        penaltyUntil = now + 180000;
        localStorage.setItem('nexus_light_penalty_until', penaltyUntil.toString());
        pingThemeServerEvent('light', 'penance_engaged');
    } else if (now >= penaltyUntil) {
        localStorage.setItem('nexus_light_penalty_until', 'served');
        sessionStorage.removeItem('nexus_horror_milestones');
        showEccentricToast("Penance served. Dark mode unlocked.", 'bi-unlock-fill', 3500);
        pingThemeServerEvent('dark', 'penance_released');
        removePenanceWidget();
        return;
    }

    renderOrUpdatePenanceWidget(penaltyUntil);

    const remainingSec = Math.max(0, Math.ceil((penaltyUntil - now) / 1000));
    const elapsedSec = 180 - remainingSec;

    let triggeredMilestones = new Set();
    try {
        const stored = sessionStorage.getItem('nexus_horror_milestones');
        if (stored) triggeredMilestones = new Set(JSON.parse(stored));
    } catch (e) {}

    [45, 90, 135].forEach(ms => {
        if (elapsedSec >= ms && !triggeredMilestones.has(ms)) {
            triggeredMilestones.add(ms);
            try {
                sessionStorage.setItem('nexus_horror_milestones', JSON.stringify(Array.from(triggeredMilestones)));
            } catch (e) {}
            triggerHorrorBlackout();
        }
    });

    if (!penanceInterval) {
        penanceInterval = setInterval(syncLightPenanceTimer, 1000);
    }
}

function getPenanceWidgetPositionStyle(placement) {
    const isMobile = typeof window !== 'undefined' && window.innerWidth < 992;
    if (placement === 'top_navbar') {
        return isMobile ? 'top: 112px; right: 12px;' : 'top: 72px; right: 24px;';
    }
    return isMobile ? 'bottom: 84px; right: 16px;' : 'bottom: 24px; right: 24px;';
}

function renderOrUpdatePenanceWidget(penaltyUntil) {
    let widget = document.getElementById('nexus-light-penance-widget');
    const placement = (document.body && document.body.dataset.lightPlacement) || 'bottom_right';
    const posStyle = getPenanceWidgetPositionStyle(placement);

    if (!widget) {
        widget = document.createElement('div');
        widget.id = 'nexus-light-penance-widget';
        widget.style.cssText = `
            position: fixed;
            ${posStyle}
            z-index: 2147483647;
            background: rgba(15, 23, 42, 0.96);
            backdrop-filter: blur(16px);
            -webkit-backdrop-filter: blur(16px);
            border: 1px solid rgba(239, 68, 68, 0.7);
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.4), 0 0 18px rgba(239, 68, 68, 0.3);
            color: #ffffff;
            padding: 8px 16px;
            border-radius: 9999px;
            font-size: 0.82rem;
            font-weight: 600;
            font-family: var(--font-mono, monospace);
            display: flex;
            align-items: center;
            gap: 8px;
            pointer-events: auto;
            user-select: none;
            cursor: pointer;
            transition: all 0.25s cubic-bezier(0.16, 1, 0.3, 1);
        `;
        document.body.appendChild(widget);
    } else {
        // Explicitly clear conflicting anchor properties before re-applying
        widget.style.top = '';
        widget.style.bottom = '';
        widget.style.left = '';
        widget.style.right = '';
        const parts = posStyle.split(';').map(s => s.trim()).filter(Boolean);
        parts.forEach(part => {
            const [k, v] = part.split(':').map(s => s.trim());
            if (k && v) widget.style[k] = v;
        });
    }

    const remainingSec = Math.max(0, Math.ceil((penaltyUntil - Date.now()) / 1000));
    const m = Math.floor(remainingSec / 60).toString().padStart(2, '0');
    const s = (remainingSec % 60).toString().padStart(2, '0');

    widget.innerHTML = `
        <span style="color: #F59E0B; font-size: 1rem;">☀️</span>
        <span style="color: #E2E8F0; font-weight: 600;">Penance:</span>
        <span style="color: #EF4444; font-weight: 800; letter-spacing: 0.05em; font-family: monospace;">${m}:${s}</span>
        <span style="color: #94A3B8; font-size: 0.72rem; border-left: 1px solid rgba(255,255,255,0.25); padding-left: 6px; text-transform: uppercase; font-weight: 700;">Locked</span>
    `;

    widget.onclick = function() {
        showEccentricToast(`Flashbang Penance Active! ${m}:${s} remaining in light mode.`, 'bi-lock-fill', 3200);
    };
}

function removePenanceWidget() {
    if (penanceInterval) {
        clearInterval(penanceInterval);
        penanceInterval = null;
    }
    horrorTriggeredMilestones.clear();
    sessionStorage.removeItem('nexus_horror_milestones');
    const widget = document.getElementById('nexus-light-penance-widget');
    if (widget) widget.remove();
}

window.toggleNexusTheme = function () {
    const isPunishEnabled = !document.body || document.body.dataset.lightPunishment !== 'false';
    const current = document.documentElement.getAttribute('data-bs-theme') || 'dark';
    const rawPenalty = localStorage.getItem('nexus_light_penalty_until');
    const penaltyUntil = (rawPenalty && rawPenalty !== 'served') ? parseInt(rawPenalty, 10) : 0;
    const now = Date.now();

    const btns = document.querySelectorAll('#theme-toggle-btn, .theme-toggle-btn');
    btns.forEach(btn => {
        btn.classList.remove('theme-wobble');
        void btn.offsetWidth;
        btn.classList.add('theme-wobble');
    });

    if (current === 'light') {
        if (isPunishEnabled && now < penaltyUntil) {
            const rem = Math.ceil((penaltyUntil - now) / 1000);
            const m = Math.floor(rem / 60).toString().padStart(2, '0');
            const s = (rem % 60).toString().padStart(2, '0');
            showEccentricToast(`Flashbang Penance Active! ${m}:${s} remaining in light mode.`, 'bi-lock-fill', 3200);
            pingThemeServerEvent('light', 'attempted_escape');
            const widget = document.getElementById('nexus-light-penance-widget');
            if (widget) {
                widget.style.transform = 'scale(1.08)';
                setTimeout(() => { if (widget) widget.style.transform = 'scale(1)'; }, 200);
            }
            return;
        }

        lightModeAttempts = 0;
        sessionStorage.setItem('nexus_light_attempts', '0');
        localStorage.removeItem('nexus_light_penalty_until');
        sessionStorage.removeItem('nexus_horror_milestones');
        removePenanceWidget();
        applyNexusTheme('dark');
        showEccentricToast('Welcome back to sanity!', 'bi-moon-stars-fill', 3500);
        pingThemeServerEvent('dark', 'switched_to_dark');
        return;
    }

    if (isPunishEnabled) {
        lightModeAttempts = 0;
        sessionStorage.setItem('nexus_light_attempts', '0');
        applyNexusTheme('light');
        const lockUntil = Date.now() + 180000;
        localStorage.setItem('nexus_light_penalty_until', lockUntil.toString());
        sessionStorage.removeItem('nexus_horror_milestones');
        syncLightPenanceTimer();
        pingThemeServerEvent('light', 'penance_engaged');
        showEccentricToast("Flashbang penalty initiated: 3-minute light mode penance begins now!", 'bi-sun-fill', 4500);
        return;
    }

    lightModeAttempts += 1;
    sessionStorage.setItem('nexus_light_attempts', lightModeAttempts.toString());
    if (lightModeAttempts === 1) {
        showEccentricToast("Really dude!?", 'bi-question-diamond-fill', 3800);
    } else if (lightModeAttempts === 2) {
        showEccentricToast("Embrace the dark side!", 'bi-moon-stars-fill', 3800);
    } else if (lightModeAttempts === 3) {
        showEccentricToast("Don't do that weirdo!", 'bi-emoji-dizzy-fill', 3800);
    } else {
        lightModeAttempts = 0;
        sessionStorage.setItem('nexus_light_attempts', '0');
        applyNexusTheme('light');
        showEccentricToast("You asked for it; now live with your choices!", 'bi-sun-fill', 4500);
    }
};
const PRESET_HEX_MAP = {
emerald: '#08B74F',
cyan: '#00D2FF',
indigo: '#818CF8',
amber: '#F59E0B',
rose: '#FB7185',
purple: '#A855F7',
teal: '#14B8A6',
orange: '#FF6B2B'
};
const PRESET_HEX_LIGHT_MAP = {
emerald: '#047857',
cyan: '#0284c7',
indigo: '#4338ca',
amber: '#b45309',
rose: '#be123c',
purple: '#7e22ce',
teal: '#0f766e',
orange: '#c2410c'
};
const PRESET_BG_DARK = {
emerald: '#050B08',
cyan: '#030d14',
indigo: '#080816',
amber: '#140d04',
rose: '#14050a',
purple: '#0d0516',
teal: '#030f0e',
orange: '#140803'
};
const PRESET_BG_LIGHT = {
emerald: '#f8fafc',
cyan: '#f0f9ff',
indigo: '#f5f3ff',
amber: '#fffbeb',
rose: '#fff1f2',
purple: '#faf5ff',
teal: '#f0fdfa',
orange: '#fff7ed'
};
function toHexByte(n) {
const h = Math.max(0, Math.min(255, Math.round(n))).toString(16);
return h.length === 1 ? '0' + h : h;
}
window.setNexusCustomHex = function (rawHex, preserveState) {
if (!rawHex) return;
let hex = rawHex.trim();
if (!hex.startsWith('#')) hex = '#' + hex;
if (!/^#[0-9a-fA-F]{6}$/.test(hex)) return;
hex = hex.toUpperCase();
const r = parseInt(hex.slice(1, 3), 16);
const g = parseInt(hex.slice(3, 5), 16);
const b = parseInt(hex.slice(5, 7), 16);
const root = document.documentElement;
const isLight = root.getAttribute('data-bs-theme') === 'light';
const bgHex = isLight ? '#f8fafc' : ('#' + toHexByte(r * 0.05) + toHexByte(g * 0.05) + toHexByte(b * 0.05));
const solidSurfaceHex = isLight ? '#ffffff' : ('#' + toHexByte(r * 0.06 + 8) + toHexByte(g * 0.06 + 8) + toHexByte(b * 0.06 + 8));
root.style.setProperty('--green', hex);
root.style.setProperty('--green-hover', hex);
root.style.setProperty('--green-rgb', `${r}, ${g}, ${b}`);
root.style.setProperty('--green-dim', `rgba(${r}, ${g}, ${b}, 0.14)`);
root.style.setProperty('--green-glow', `rgba(${r}, ${g}, ${b}, 0.32)`);
root.style.setProperty('--shadow-green', `0 0 24px rgba(${r}, ${g}, ${b}, 0.22)`);
root.style.setProperty('--border-hover', `rgba(${r}, ${g}, ${b}, 0.45)`);
root.style.setProperty('--glass-border', `rgba(${r}, ${g}, ${b}, 0.22)`);
root.style.setProperty('--bg', bgHex);
root.style.setProperty('--surface-solid', solidSurfaceHex);
if (isLight) {
root.style.setProperty('--bg-gradient', `radial-gradient(ellipse 80% 50% at 50% -10%, rgba(${r}, ${g}, ${b}, 0.10), transparent 70%)`);
root.style.setProperty('--glass-bg', '#ffffff');
root.style.setProperty('--navbar-bg', '#ffffff');
root.style.setProperty('--toast-bg', 'rgba(255, 255, 255, 0.96)');
root.style.setProperty('--input-bg', '#ffffff');
root.style.setProperty('--input-bg-focus', '#ffffff');
} else {
root.style.setProperty('--bg-gradient', `radial-gradient(ellipse 80% 50% at 50% -10%, rgba(${r}, ${g}, ${b}, 0.18), transparent 70%)`);
root.style.setProperty('--glass-bg', `rgba(${Math.round(r * 0.08 + 10)}, ${Math.round(g * 0.08 + 10)}, ${Math.round(b * 0.08 + 10)}, 0.84)`);
root.style.setProperty('--navbar-bg', `rgba(${Math.round(r * 0.05 + 4)}, ${Math.round(g * 0.05 + 4)}, ${Math.round(b * 0.05 + 4)}, 0.84)`);
root.style.setProperty('--toast-bg', `rgba(${Math.round(r * 0.06 + 10)}, ${Math.round(g * 0.06 + 10)}, ${Math.round(b * 0.06 + 10)}, 0.96)`);
root.style.setProperty('--input-bg', `rgba(${Math.round(r * 0.06 + 10)}, ${Math.round(g * 0.06 + 10)}, ${Math.round(b * 0.06 + 10)}, 0.88)`);
root.style.setProperty('--input-bg-focus', `rgba(${Math.round(r * 0.08 + 13)}, ${Math.round(g * 0.08 + 13)}, ${Math.round(b * 0.08 + 13)}, 0.98)`);
}
root.setAttribute('data-accent', 'custom');
if (!preserveState) {
localStorage.setItem('nexus_accent', 'custom');
localStorage.setItem('nexus_custom_hex', hex);
}
const picker = document.getElementById('fx-custom-hex-picker');
const input = document.getElementById('fx-custom-hex-input');
const label = document.getElementById('fx-hex-label');
if (picker) picker.value = hex;
if (input) input.value = hex;
if (label) label.textContent = hex;
if (typeof window.syncAccentUIElements === 'function') {
window.syncAccentUIElements('custom', hex);
}
updateNexusDynamicFavicon(hex, bgHex);
};
function updateNexusDynamicFavicon(hexCode, surfaceColor) {
if (!hexCode) return;
try {
var metaTheme = document.getElementById('nexus-theme-color-meta');
if (metaTheme) metaTheme.setAttribute('content', surfaceColor || '#050B08');
if (typeof window.HTMLCanvasElement === 'undefined') return;
var canvas = document.createElement('canvas');
canvas.width = 32;
canvas.height = 32;
var ctx = canvas.getContext('2d');
if (!ctx) return;
var c = hexCode.replace('#', '');
var full = (c.length === 3) ? c.split('').map(function(x) { return x + x; }).join('') : c;
var r = parseInt(full.slice(0, 2), 16) || 8;
var g = parseInt(full.slice(2, 4), 16) || 183;
var b = parseInt(full.slice(4, 6), 16) || 79;
var bright = 'rgb(' + Math.min(255, Math.round(r * 0.6 + 102)) + ',' + Math.min(255, Math.round(g * 0.6 + 102)) + ',' + Math.min(255, Math.round(b * 0.6 + 102)) + ')';
function roundRect(ctx, x, y, w, h, radius) {
ctx.beginPath();
ctx.moveTo(x + radius, y);
ctx.arcTo(x + w, y, x + w, y + h, radius);
ctx.arcTo(x + w, y + h, x, y + h, radius);
ctx.arcTo(x, y + h, x, y, radius);
ctx.arcTo(x, y, x + w, y, radius);
ctx.closePath();
}
ctx.clearRect(0, 0, 32, 32);
roundRect(ctx, 1.5, 1.5, 29, 29, 7);
var bgGrad = ctx.createLinearGradient(0, 0, 32, 32);
bgGrad.addColorStop(0, '#' + toHexByte(r * 0.06 + 10) + toHexByte(g * 0.06 + 10) + toHexByte(b * 0.06 + 10));
bgGrad.addColorStop(1, '#' + toHexByte(r * 0.04 + 4) + toHexByte(g * 0.04 + 4) + toHexByte(b * 0.04 + 4));
ctx.fillStyle = bgGrad;
ctx.fill();
ctx.lineWidth = 1.6;
ctx.strokeStyle = hexCode;
ctx.stroke();
ctx.beginPath();
ctx.arc(16, 16, 11, 0, Math.PI * 2);
ctx.fillStyle = hexCode + '28';
ctx.fill();
var pGrad = ctx.createLinearGradient(0, 8, 0, 24);
pGrad.addColorStop(0, bright);
pGrad.addColorStop(1, hexCode);
ctx.fillStyle = pGrad;
roundRect(ctx, 8, 8, 3.8, 16, 1.8);
ctx.fill();
roundRect(ctx, 20.2, 8, 3.8, 16, 1.8);
ctx.fill();
ctx.beginPath();
ctx.moveTo(8.5, 8.5);
ctx.lineTo(12.5, 8.5);
ctx.lineTo(23.5, 23.5);
ctx.lineTo(19.5, 23.5);
ctx.closePath();
var beamGrad = ctx.createLinearGradient(8, 8, 24, 24);
beamGrad.addColorStop(0, bright);
beamGrad.addColorStop(0.5, '#FFFFFF');
beamGrad.addColorStop(1, hexCode);
ctx.fillStyle = beamGrad;
ctx.fill();
ctx.beginPath();
ctx.arc(10.2, 9.8, 1.6, 0, Math.PI * 2);
ctx.fillStyle = '#FFFFFF';
ctx.fill();
ctx.beginPath();
ctx.arc(21.8, 22.2, 1.6, 0, Math.PI * 2);
ctx.fillStyle = '#FFFFFF';
ctx.fill();
var pngUri = canvas.toDataURL('image/png');
var f32 = document.getElementById('nexus-favicon-32');
if (f32) f32.href = pngUri;
var f16 = document.getElementById('nexus-favicon-16');
if (f16) f16.href = pngUri;
} catch (e) {}
}
window.updateNexusDynamicFavicon = updateNexusDynamicFavicon;
function applyNexusAccent(accent) {
const storedOrArg = accent || localStorage.getItem('nexus_accent') || 'emerald';
const selected = (storedOrArg === 'custom' || PRESET_HEX_MAP[storedOrArg]) ? storedOrArg : 'emerald';
if (selected === 'custom') {
const hex = localStorage.getItem('nexus_custom_hex') || '#08B74F';
window.setNexusCustomHex(hex);
return;
}
const root = document.documentElement;
const dynamicProps = [
'--green', '--green-hover', '--green-rgb', '--green-dim', '--green-glow',
'--shadow-green', '--border-hover', '--glass-border',
'--bg', '--bg-gradient', '--glass-bg', '--surface-solid',
'--navbar-bg', '--toast-bg', '--input-bg', '--input-bg-focus'
];
dynamicProps.forEach(prop => root.style.removeProperty(prop));
root.setAttribute('data-accent', selected);
localStorage.setItem('nexus_accent', selected);
const isLight = root.getAttribute('data-bs-theme') === 'light';
const presetHex = (isLight ? PRESET_HEX_LIGHT_MAP[selected] : PRESET_HEX_MAP[selected]) || (isLight ? '#047857' : '#08B74F');
const surfaceBg = (isLight ? PRESET_BG_LIGHT[selected] : PRESET_BG_DARK[selected]) || (isLight ? '#f8fafc' : '#050B08');
if (isLight) {
    root.style.setProperty('--green', presetHex);
    root.style.setProperty('--green-hover', presetHex);
}
const picker = document.getElementById('fx-custom-hex-picker');
const input = document.getElementById('fx-custom-hex-input');
const label = document.getElementById('fx-hex-label');
if (picker) picker.value = presetHex;
if (input) input.value = presetHex;
if (label) label.textContent = presetHex;
if (typeof window.syncAccentUIElements === 'function') {
window.syncAccentUIElements(selected, presetHex);
}
updateNexusDynamicFavicon(presetHex, surfaceBg);
}
window.setNexusAccent = function (accent) {
applyNexusAccent(accent);
};
function initTechnicalCursor() {
if (isMobileDevice() || !window.matchMedia || !window.matchMedia('(pointer: fine)').matches) {
document.body.classList.add('nexus-cursor-disabled');
return;
}
const cursorSetting = localStorage.getItem('nexus_cursor') || 'magnetic';
if (cursorSetting === 'off') {
document.body.classList.add('nexus-cursor-disabled');
return;
}
let dot = document.querySelector('.nexus-cursor-dot');
let ring = document.querySelector('.nexus-cursor-ring');
if (!dot) {
dot = document.createElement('div');
dot.className = 'nexus-cursor-dot';
document.body.appendChild(dot);
}
if (!ring) {
ring = document.createElement('div');
ring.className = 'nexus-cursor-ring';
document.body.appendChild(ring);
}
let mouseX = -100;
let mouseY = -100;
let ringX = -100;
let ringY = -100;
let targetX = -100;
let targetY = -100;
let magneticTarget = null;
window.addEventListener('mousemove', function (e) {
mouseX = e.clientX;
mouseY = e.clientY;
dot.style.transform = `translate3d(${mouseX}px, ${mouseY}px, 0) translate(-50%, -50%)`;
if (magneticTarget) {
const rect = magneticTarget.getBoundingClientRect();
targetX = rect.left + rect.width / 2;
targetY = rect.top + rect.height / 2;
} else {
targetX = mouseX;
targetY = mouseY;
}
});
function renderCursor() {
const ease = magneticTarget ? 0.25 : 0.18;
ringX += (targetX - ringX) * ease;
ringY += (targetY - ringY) * ease;
ring.style.transform = `translate3d(${ringX}px, ${ringY}px, 0) translate(-50%, -50%)`;
requestAnimationFrame(renderCursor);
}
requestAnimationFrame(renderCursor);
window.addEventListener('mousedown', function (e) {
ring.classList.add('cursor-active');
const ripple = document.createElement('div');
ripple.className = 'nexus-cursor-ripple';
ripple.style.left = `${e.clientX}px`;
ripple.style.top = `${e.clientY}px`;
document.body.appendChild(ripple);
setTimeout(() => ripple.remove(), 450);
});
window.addEventListener('mouseup', function () {
ring.classList.remove('cursor-active');
});
document.addEventListener('mouseover', function (e) {
const target = e.target.closest('a, button, .btn, .date-btn, .form-check-input, .dropdown-item');
if (target) {
ring.classList.add('cursor-hover');
if (target.classList.contains('btn') || target.classList.contains('date-btn') || target.tagName === 'BUTTON') {
magneticTarget = target;
}
}
});
document.addEventListener('mouseout', function (e) {
const target = e.target.closest('a, button, .btn, .date-btn, .form-check-input, .dropdown-item');
if (target) {
ring.classList.remove('cursor-hover');
if (magneticTarget === target) {
magneticTarget = null;
}
}
});
document.addEventListener('mouseleave', function () {
dot.style.opacity = '0';
ring.style.opacity = '0';
magneticTarget = null;
});
document.addEventListener('mouseenter', function () {
dot.style.opacity = '1';
ring.style.opacity = '1';
});
window.addEventListener('blur', function () {
dot.style.opacity = '0';
ring.style.opacity = '0';
magneticTarget = null;
});
document.addEventListener('visibilitychange', function () {
if (document.hidden) {
    dot.style.opacity = '0';
    ring.style.opacity = '0';
    magneticTarget = null;
}
});
window.addEventListener('focus', function () {
if (mouseX > 0 && mouseY > 0) {
    dot.style.opacity = '1';
    ring.style.opacity = '1';
}
});
}
let isForegroundScattered = false;
let startledTimeoutId = null;
let activeWobbleAnim = null;
function getScatterTargets() {
const main = document.querySelector('main.main-content');
if (!main) return [];
const targets = [];
const containers = Array.from(main.querySelectorAll('.container, .container-fluid'));
if (containers.length === 0) {
Array.from(main.children).forEach(child => targets.push(child));
} else {
containers.forEach(container => {
Array.from(container.children).forEach(section => {
if (section.matches('.row') && !section.classList.contains('glass') && !section.classList.contains('card')) {
Array.from(section.children).forEach(col => {
const directCards = Array.from(col.children).filter(child => child.classList.contains('glass') || child.classList.contains('card'));
if (directCards.length > 0) {
directCards.forEach(c => targets.push(c));
} else {
const allCards = Array.from(col.querySelectorAll('.glass, .card'));
if (allCards.length > 0) {
const topCards = allCards.filter(c => !allCards.some(other => other !== c && other.contains(c)));
topCards.forEach(c => targets.push(c));
} else {
targets.push(col);
}
}
});
} else {
targets.push(section);
}
});
});
}
let uniqueTargets = Array.from(new Set(targets)).filter(el => {
if (!el || typeof el.closest !== 'function') return false;
return !el.closest('#zen-restore-banner') &&
!el.closest('.clockwork-watermark-container') &&
!el.classList.contains('modal') &&
!el.closest('.modal');
});
uniqueTargets = uniqueTargets.filter(el => {
return !uniqueTargets.some(other => other !== el && other.contains(el));
});
const footer = document.querySelector('footer.footer-custom');
if (footer && !uniqueTargets.includes(footer)) {
uniqueTargets.push(footer);
}
return uniqueTargets;
}
window.toggleForegroundScatter = function () {
isForegroundScattered = !isForegroundScattered;
const body = document.body;
const restoreBanner = document.getElementById('zen-restore-banner');
const navbar = document.querySelector('.navbar-custom');
const watermark = document.getElementById('clockwork-watermark');
document.querySelectorAll('.dropdown-menu.show').forEach(m => m.classList.remove('show'));
document.querySelectorAll('.dropdown-toggle.show').forEach(b => {
b.classList.remove('show');
b.setAttribute('aria-expanded', 'false');
});
try {
document.querySelectorAll('.modal.show').forEach(m => {
if (window.bootstrap && bootstrap.Modal) {
const inst = bootstrap.Modal.getInstance(m);
if (inst) inst.hide();
}
m.classList.remove('show');
m.style.display = 'none';
m.setAttribute('aria-hidden', 'true');
});
document.querySelectorAll('.modal-backdrop').forEach(b => b.remove());
document.body.classList.remove('modal-open');
document.body.style.removeProperty('overflow');
document.body.style.removeProperty('padding-right');
const navCollapse = document.getElementById('navbarMain');
if (navCollapse && navCollapse.classList.contains('show')) {
navCollapse.classList.remove('show');
}
} catch (e) {}
if (startledTimeoutId) {
clearTimeout(startledTimeoutId);
startledTimeoutId = null;
}
if (activeWobbleAnim) {
activeWobbleAnim.cancel();
activeWobbleAnim = null;
}
const targets = getScatterTargets();
const trajectories = [
{ transform: 'translate(-145vw, -20vh) rotate(-38deg) scale(0.72)', duration: 1750 },
{ transform: 'translate(145vw, 18vh) rotate(40deg) scale(0.72)', duration: 1800 },
{ transform: 'translate(15vw, -145vh) rotate(-28deg) scale(0.68)', duration: 1650 },
{ transform: 'translate(-20vw, 145vh) rotate(30deg) scale(0.68)', duration: 1900 },
{ transform: 'translate(135vw, -125vh) rotate(55deg) scale(0.65)', duration: 1850 },
{ transform: 'translate(-135vw, 125vh) rotate(-52deg) scale(0.65)', duration: 1950 },
];
if (isForegroundScattered) {
body.classList.add('foreground-scattered');
if (restoreBanner) {
restoreBanner.classList.add('active');
restoreBanner.style.display = 'block';
restoreBanner.removeAttribute('aria-hidden');
const rBtn = restoreBanner.querySelector('button');
if (rBtn) { rBtn.tabIndex = 0; rBtn.removeAttribute('aria-hidden'); }
restoreBanner.style.opacity = '1';
restoreBanner.style.pointerEvents = 'auto';
restoreBanner.style.transform = 'translateX(-50%) translateY(0)';
}
if (navbar) {
navbar.style.transition = 'transform 1.1s cubic-bezier(0.16, 1, 0.3, 1), opacity 0.9s ease';
navbar.style.transform = 'translateY(-92%)';
navbar.style.opacity = '0.2';
}
if (watermark) {
watermark.style.display = 'block';
watermark.style.opacity = '0.88';
watermark.style.filter = 'drop-shadow(0 0 24px var(--green-glow, rgba(8, 183, 79, 0.45)))';
}
if (typeof startWatermarkAnimation === 'function') startWatermarkAnimation(true);
const total = targets.length;
const startledIndex = total > 2 ? total - 2 : total - 1;
targets.forEach((el, index) => {
if (index === startledIndex && total > 1) {
el.style.transition = 'none';
el.style.transform = 'none';
el.style.opacity = '1';
startledTimeoutId = setTimeout(() => {
if (!isForegroundScattered) return;
try {
activeWobbleAnim = el.animate([
{ transform: 'scale(1) rotate(0deg)' },
{ transform: 'scale(1.12) rotate(-9deg)' },
{ transform: 'scale(1.14) rotate(9deg)' },
{ transform: 'scale(1.18) rotate(-7deg)' },
{ transform: 'scale(1.20) rotate(7deg)' },
{ transform: 'scale(1.08) rotate(0deg)' }
], {
duration: 750,
easing: 'ease-in-out',
iterations: 1,
fill: 'forwards'
});
} catch (err) {}
startledTimeoutId = setTimeout(() => {
if (!isForegroundScattered) return;
el.style.transition = 'transform 0.85s cubic-bezier(0.7, 0, 0.9, 0.2), opacity 0.65s ease';
el.style.transform = 'translate(155vw, 90vh) rotate(75deg) scale(0.3)';
el.style.opacity = '0';
el.style.pointerEvents = 'none';
}, 800);
}, 650);
} else {
const traj = trajectories[index % trajectories.length];
const delay = (index % 6) * 140;
el.style.transition = `transform ${traj.duration}ms cubic-bezier(0.35, -0.15, 0.35, 1.25) ${delay}ms, opacity 900ms ease ${delay}ms`;
el.style.transform = traj.transform;
el.style.opacity = '0';
el.style.pointerEvents = 'none';
}
});
} else {
body.classList.remove('foreground-scattered');
if (restoreBanner) {
restoreBanner.classList.remove('active');
restoreBanner.style.display = 'none';
restoreBanner.setAttribute('aria-hidden', 'true');
const rBtn = restoreBanner.querySelector('button');
if (rBtn) { rBtn.tabIndex = -1; rBtn.setAttribute('aria-hidden', 'true'); }
restoreBanner.style.opacity = '0';
restoreBanner.style.pointerEvents = 'none';
restoreBanner.style.transform = 'translateX(-50%) translateY(100px)';
}
if (navbar) {
navbar.style.transform = '';
navbar.style.opacity = '';
}
if (watermark) {
applyWatermarkSettings();
}
targets.forEach(el => {
el.style.transition = 'transform 0.75s cubic-bezier(0.16, 1, 0.3, 1), opacity 0.55s ease';
el.style.transform = '';
el.style.opacity = '';
el.style.pointerEvents = '';
setTimeout(() => {
el.style.transition = '';
}, 800);
});
}
};
document.addEventListener('keydown', function (e) {
if (e.key === 'Escape' && isForegroundScattered) {
window.toggleForegroundScatter();
}
});
let isNavigatingTransition = false;
let transitionPanickingTimeout = null;
let transitionPanickingTimeout2 = null;
let activeTransitionWobble = null;
const transitionTrajectories = [
{ transform: 'translate(-125vw, -18vh) rotate(-30deg) scale(0.72)', duration: 440 },
{ transform: 'translate(125vw, 15vh) rotate(32deg) scale(0.72)', duration: 460 },
{ transform: 'translate(12vw, -125vh) rotate(-22deg) scale(0.70)', duration: 420 },
{ transform: 'translate(-15vw, 125vh) rotate(25deg) scale(0.70)', duration: 470 },
{ transform: 'translate(115vw, -105vh) rotate(45deg) scale(0.68)', duration: 450 },
{ transform: 'translate(-115vw, 105vh) rotate(-42deg) scale(0.68)', duration: 480 },
];
function handleIncomingZenTransition() {
const isIncoming = sessionStorage.getItem('nexus_zen_transition_state') === 'incoming';
if (!isIncoming) {
document.documentElement.classList.remove('zen-incoming-page');
return;
}
sessionStorage.removeItem('nexus_zen_transition_state');
const targets = getScatterTargets();
const navbar = document.querySelector('.navbar-custom');
const watermark = document.getElementById('clockwork-watermark');
targets.forEach((el, index) => {
const traj = transitionTrajectories[index % transitionTrajectories.length];
el.style.transition = 'none';
el.style.transform = traj.transform;
el.style.opacity = '0';
el.style.pointerEvents = 'none';
});
if (navbar) {
navbar.style.transition = 'none';
navbar.style.transform = 'translateY(-92%)';
navbar.style.opacity = '0.2';
}
if (watermark) {
watermark.style.display = 'block';
watermark.style.opacity = '0.88';
watermark.style.filter = 'drop-shadow(0 0 24px var(--green-glow, rgba(8, 183, 79, 0.45)))';
}
if (typeof startWatermarkAnimation === 'function') startWatermarkAnimation(true);
void document.body.offsetHeight;
document.documentElement.classList.remove('zen-incoming-page');
setTimeout(() => {
if (navbar) {
navbar.style.transition = 'transform 0.65s cubic-bezier(0.16, 1, 0.3, 1), opacity 0.5s ease';
navbar.style.transform = '';
navbar.style.opacity = '';
}
if (watermark) {
applyWatermarkSettings();
}
targets.forEach((el, index) => {
const delay = Math.min(index * 45, 260);
el.style.transition = `transform 0.7s cubic-bezier(0.16, 1, 0.3, 1) ${delay}ms, opacity 0.5s ease ${delay}ms`;
el.style.transform = '';
el.style.opacity = '';
el.style.pointerEvents = '';
setTimeout(() => {
el.style.transition = '';
}, 750 + delay);
});
isForegroundScattered = false;
}, 180);
}
function initZenPageTransitions() {
document.addEventListener('click', function (e) {
if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
if (localStorage.getItem('nexus_zen_transitions') !== 'true') return;
const anchor = e.target.closest('a');
if (!anchor) return;
if (anchor.target && anchor.target !== '_self') return;
if (anchor.hasAttribute('download')) return;
if (anchor.hasAttribute('data-bs-toggle') || anchor.hasAttribute('data-bs-target')) return;
if (
anchor.hasAttribute('hx-get') ||
anchor.hasAttribute('hx-post') ||
anchor.hasAttribute('data-no-transition') ||
anchor.classList.contains('no-transition') ||
anchor.hasAttribute('data-seamless') ||
anchor.classList.contains('date-btn') ||
anchor.closest('[data-no-transition]') ||
anchor.closest('[data-seamless]') ||
anchor.closest('[hx-boost="true"]') ||
anchor.closest('[hx-target]')
) return;
const rawHref = anchor.getAttribute('href');
if (!rawHref || rawHref.startsWith('#') || rawHref.startsWith('javascript:') || rawHref.startsWith('mailto:') || rawHref.startsWith('tel:')) return;
if (rawHref.startsWith('?')) return;
if (anchor.origin !== window.location.origin) return;
if (anchor.href === window.location.href) return;
const currentRoute = (window.location.pathname.replace(/\/+$/, '') || '/').toLowerCase();
const targetRoute = (anchor.pathname.replace(/\/+$/, '') || '/').toLowerCase();
if (targetRoute === currentRoute) {
return;
}
const pathname = anchor.pathname;
if (pathname.includes('/operations/export/') || pathname.startsWith('/api/')) return;
if (isNavigatingTransition) {
e.preventDefault();
return;
}
e.preventDefault();
isNavigatingTransition = true;
document.querySelectorAll('.dropdown-menu.show').forEach(m => m.classList.remove('show'));
document.querySelectorAll('.dropdown-toggle.show').forEach(b => {
b.classList.remove('show');
b.setAttribute('aria-expanded', 'false');
});
try {
document.querySelectorAll('.modal.show').forEach(m => {
if (window.bootstrap && bootstrap.Modal) {
const inst = bootstrap.Modal.getInstance(m);
if (inst) inst.hide();
}
m.classList.remove('show');
m.style.display = 'none';
m.setAttribute('aria-hidden', 'true');
});
document.querySelectorAll('.modal-backdrop').forEach(b => b.remove());
document.body.classList.remove('modal-open');
document.body.style.removeProperty('overflow');
document.body.style.removeProperty('padding-right');
const navCollapse = document.getElementById('navbarMain');
if (navCollapse && navCollapse.classList.contains('show')) {
navCollapse.classList.remove('show');
}
} catch (e) {}
const targets = getScatterTargets();
const navbar = document.querySelector('.navbar-custom');
const watermark = document.getElementById('clockwork-watermark');
if (navbar) {
navbar.style.transition = 'transform 0.65s cubic-bezier(0.16, 1, 0.3, 1), opacity 0.5s ease';
navbar.style.transform = 'translateY(-92%)';
navbar.style.opacity = '0.2';
}
if (watermark) {
watermark.style.display = 'block';
watermark.style.opacity = '0.88';
watermark.style.filter = 'drop-shadow(0 0 24px var(--green-glow, rgba(8, 183, 79, 0.45)))';
}
if (typeof startWatermarkAnimation === 'function') startWatermarkAnimation(true);
const total = targets.length;
const hesitantIndex = total > 2 ? total - 2 : total - 1;
targets.forEach((el, index) => {
if (index === hesitantIndex && total > 1) {
el.style.transition = 'none';
el.style.transform = 'none';
el.style.opacity = '1';
transitionPanickingTimeout = setTimeout(() => {
if (!isNavigatingTransition) return;
try {
activeTransitionWobble = el.animate([
{ transform: 'scale(1) rotate(0deg)' },
{ transform: 'scale(1.10) rotate(-8deg)' },
{ transform: 'scale(1.15) rotate(8deg)' },
{ transform: 'scale(1.12) rotate(-6deg)' },
{ transform: 'scale(1.08) rotate(6deg)' },
{ transform: 'scale(1) rotate(0deg)' }
], {
duration: 220,
easing: 'ease-in-out',
iterations: 1,
fill: 'forwards'
});
} catch (err) {}
transitionPanickingTimeout2 = setTimeout(() => {
if (!isNavigatingTransition) return;
el.style.transition = 'transform 0.36s cubic-bezier(0.7, 0, 0.9, 0.2), opacity 0.28s ease';
el.style.transform = 'translate(145vw, 85vh) rotate(70deg) scale(0.32)';
el.style.opacity = '0';
el.style.pointerEvents = 'none';
}, 230);
}, 160);
} else {
const traj = transitionTrajectories[index % transitionTrajectories.length];
const delay = (index % 4) * 30;
el.style.transition = `transform ${traj.duration}ms cubic-bezier(0.35, -0.15, 0.35, 1.25) ${delay}ms, opacity 360ms ease ${delay}ms`;
el.style.transform = traj.transform;
el.style.opacity = '0';
el.style.pointerEvents = 'none';
}
});
sessionStorage.setItem('nexus_zen_transition_state', 'incoming');
sessionStorage.setItem('nexus_zen_target_route', targetRoute);
setTimeout(() => {
window.location.href = anchor.href;
}, 180);
});
window.addEventListener('pageshow', function (event) {
isNavigatingTransition = false;
if (transitionPanickingTimeout) clearTimeout(transitionPanickingTimeout);
if (transitionPanickingTimeout2) clearTimeout(transitionPanickingTimeout2);
if (activeTransitionWobble) activeTransitionWobble.cancel();
document.documentElement.classList.remove('zen-incoming-page');
getScatterTargets().forEach(el => {
    el.style.transition = '';
    el.style.transform = '';
    el.style.opacity = '';
    el.style.pointerEvents = '';
});
const navbar = document.querySelector('.navbar-custom');
if (navbar) {
    navbar.style.transition = '';
    navbar.style.transform = '';
    navbar.style.opacity = '';
}
});
}
function startEngine() {
applyNexusTheme();
applyNexusAccent();
syncLightPenanceTimer();
initEdgeGearInteractivity();
initTechnicalCursor();
handleIncomingZenTransition();
initZenPageTransitions();
applyWatermarkSettings();
const reducedMotionQuery = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)');
const prefersReducedMotion = reducedMotionQuery ? reducedMotionQuery.matches : false;
if (prefersReducedMotion) {
const now = new Date();
const angles = calculateClockAngles(now);
applyHandRotations(angles.hourAngle, angles.minuteAngle, angles.secondAngle);
setInterval(function () {
const d = new Date();
const a = calculateClockAngles(d);
applyHandRotations(a.hourAngle, a.minuteAngle, a.secondAngle);
}, 1000);
}
}
if (typeof window !== 'undefined') {
window.__campusNexusClockwork = {
calculateClockAngles: calculateClockAngles,
applyHandRotations: applyHandRotations,
setNexusAccent: applyNexusAccent,
applyNexusTheme: applyNexusTheme,
toggleForegroundScatter: window.toggleForegroundScatter,
setNexusZenTransitions: window.setNexusZenTransitions,
};
}
if (document.readyState === 'loading') {
document.addEventListener('DOMContentLoaded', startEngine);
} else {
startEngine();
}
})();