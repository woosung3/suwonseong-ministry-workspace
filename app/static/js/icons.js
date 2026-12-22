/* Crisp 1.5px stroke SVG icons & tinted editorial initial avatars (Dribbble / Ubuntu design system) */
window.Icons = {
  svg(paths, size = 17) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
  },
  grid: () => window.Icons.svg('<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>'),
  calendar: () => window.Icons.svg('<rect x="3" y="4" width="18" height="18" rx="2.5"/><path d="M16 2v4M8 2v4M3 10h18"/>'),
  user: () => window.Icons.svg('<circle cx="12" cy="8" r="4"/><path d="M4 20c1.6-3.5 4.5-5 8-5s6.4 1.5 8 5"/>'),
  book: () => window.Icons.svg('<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/>'),
  users: () => window.Icons.svg('<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>'),
  list: () => window.Icons.svg('<path d="M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01"/>'),
  megaphone: () => window.Icons.svg('<path d="M3 11v2a1 1 0 0 0 1 1h2l4 5V5L6 10H4a1 1 0 0 0-1 1z"/><path d="M14 8.5a5 5 0 0 1 0 7"/><path d="M17.5 6a8.5 8.5 0 0 1 0 12"/>'),
  briefcase: () => window.Icons.svg('<rect x="2" y="7" width="20" height="14" rx="2.5"/><path d="M16 7V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v2"/>'),
  file: () => window.Icons.svg('<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h5"/>'),
  grad: () => window.Icons.svg('<path d="M22 10L12 5 2 10l10 5 10-5z"/><path d="M6 12.5V17c0 1.5 2.7 3 6 3s6-1.5 6-3v-4.5"/>'),
  flag: () => window.Icons.svg('<path d="M4 21V4"/><path d="M4 5h11l-1.5 4L15 13H4"/>'),
  coffee: () => window.Icons.svg('<path d="M17 8h1a4 4 0 0 1 0 8h-1"/><path d="M3 8h14v7a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V8z"/>'),
  folder: () => window.Icons.svg('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>'),
  sparkle: () => window.Icons.svg('<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/>'),
  settings: () => window.Icons.svg('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09c-.66 0-1.25.4-1.51 1z"/>'),
  checkCircle: () => window.Icons.svg('<circle cx="12" cy="12" r="9"/><path d="M8.5 12.3l2.3 2.3 4.7-5"/>'),
  alertTriangle: () => window.Icons.svg('<path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>'),
  bell: () => window.Icons.svg('<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>'),
  search: () => window.Icons.svg('<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.35-4.35"/>', 15),
  plus: () => window.Icons.svg('<path d="M12 5v14M5 12h14"/>', 15),
  arrowUpRight: () => window.Icons.svg('<path d="M7 17L17 7M8 7h9v9"/>', 15),
  medallion(iconName, tone = "olive") {
    const fn = window.Icons[iconName] || window.Icons.grid;
    return `<span class="icon-medallion tone-${tone}">${fn()}</span>`;
  },
  checkBox: (done) => done
    ? `<span class="chk-box done"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#FAF8F4" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 13l4 4L19 7"/></svg></span>`
    : `<span class="chk-box"></span>`,
};

window.avatarCircle = function (name, size = 26) {
  const n = (name || "?").trim();
  const ch = n.slice(0, 1);
  const tones = [
    ["#DCE3D1", "#2B381B"], // sage olive
    ["#EDD6CC", "#7D3520"], // warm terracotta
    ["#E8E0D1", "#543B24"], // warm sand
    ["#DFDBD2", "#3C322A"], // stone
  ];
  let sum = 0;
  for (let i = 0; i < n.length; i++) sum += n.charCodeAt(i);
  const [bg, fg] = tones[sum % tones.length];
  return `<span class="avatar-dot" style="width:${size}px;height:${size}px;background:${bg};color:${fg};font-size:${Math.round(size * 0.44)}px;">${esc(ch)}</span>`;
};
