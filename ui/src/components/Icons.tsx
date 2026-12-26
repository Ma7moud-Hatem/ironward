import React from "react";

interface IconProps {
  size?: number;
  className?: string;
}

const base = (size = 16) => ({
  width: size,
  height: size,
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.65,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
});

/** Innovative Ironward "Interlock Gate" emblem: octagonal aperture + steel pillars + V-gate + brass deadbolt */
export const LogoMark: React.FC<IconProps> = ({ size = 24 }) => (
  <svg width={size} height={size} viewBox="0 0 128 128" fill="none">
    <path
      d="M40 16 H88 L112 40 V88 L88 112 H40 L16 88 V40 Z"
      fill="#11161F"
      stroke="#3D4B61"
      strokeWidth="6"
    />
    <path d="M40 34 V94" stroke="#E6ECF5" strokeWidth="10" strokeLinecap="square" />
    <path d="M88 34 V94" stroke="#E6ECF5" strokeWidth="10" strokeLinecap="square" />
    <path
      d="M40 50 L64 78 L88 50"
      stroke="#22C98A"
      strokeWidth="9"
      strokeLinecap="square"
      strokeLinejoin="miter"
    />
    <rect x="26" y="59" width="76" height="12" rx="2.5" fill="#F0A83A" />
    <rect x="59" y="32" width="10" height="24" rx="2" fill="#F0A83A" />
  </svg>
);

export const IconGrid: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <rect x="3" y="3" width="7" height="7" rx="1" />
    <rect x="14" y="3" width="7" height="7" rx="1" />
    <rect x="3" y="14" width="7" height="7" rx="1" />
    <rect x="14" y="14" width="7" height="7" rx="1" />
  </svg>
);

export const IconRules: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <path d="M4 7h16M4 12h16M4 17h10" />
  </svg>
);

export const IconClock: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v5l3.5 2" />
  </svg>
);

export const IconChart: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <path d="M4 19h16M6 16l4-5 4 3 5-7" />
  </svg>
);

export const IconSettings: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <circle cx="12" cy="12" r="3" />
    <path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1" />
  </svg>
);

export const IconLock: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <rect x="5" y="11" width="14" height="10" rx="1.5" />
    <path d="M8 11V8a4 4 0 018 0v3" />
  </svg>
);

export const IconUnlock: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <rect x="5" y="11" width="14" height="10" rx="1.5" />
    <path d="M8 11V8a4 4 0 017.5-1.9" />
  </svg>
);

export const IconShield: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <path d="M12 3l8 3.5V12c0 4.5-3.2 7.8-8 9.2-4.8-1.4-8-4.7-8-9.2V6.5L12 3z" />
    <path d="M9 12l2 2 4-4" />
  </svg>
);

export const IconSound: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <path d="M11 5L6 9H3v6h3l5 4V5z" />
    <path d="M15.5 8.5a5 5 0 010 7" />
    <path d="M18.5 5.5a9 9 0 010 13" />
  </svg>
);

export const IconMute: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <path d="M11 5L6 9H3v6h3l5 4V5z" />
    <path d="M16 9l5 6M21 9l-5 6" />
  </svg>
);

export const IconPlus: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <path d="M12 5v14M5 12h14" />
  </svg>
);

export const IconTrash: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13" />
  </svg>
);

export const IconRefresh: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <path d="M20 11a8 8 0 10-2.3 5.7M20 4v7h-7" />
  </svg>
);

export const IconEdit: React.FC<IconProps> = ({ size }) => (
  <svg {...base(size)}>
    <path d="M12 20h9" />
    <path d="M16.5 3.5a2.1 2.1 0 013 3L7 19l-4 1 1-4 12.5-12.5z" />
  </svg>
);
