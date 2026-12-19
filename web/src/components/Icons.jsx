export function HeroPourArt({ width = 180, color = "#FFFFFF", shadowColor = "rgba(0,0,0,0.22)" }) {
  return (
    <svg
      width={width}
      height={Math.round(width * 0.92)}
      viewBox="0 0 220 200"
      fill="none"
      aria-hidden="true"
    >
      {/* Subtle drop shadow offset */}
      <g transform="translate(4, 5)" stroke={shadowColor} strokeWidth="4" strokeLinecap="round" strokeLinejoin="round">
        <path d="M56 82H164L134 128H86L56 82Z" />
        <path d="M72 134H148V154C148 167 137 176 124 176H96C83 176 72 167 72 154V134Z" />
        <path d="M148 142H160C168 142 173 148 173 155C173 162 168 168 160 168H148" />
        <path d="M148 64C162 52 176 47 192 47" />
      </g>
      {/* Main crisp line-art */}
      <g stroke={color} strokeWidth="4" strokeLinecap="round" strokeLinejoin="round">
        {/* Plus accent */}
        <path d="M36 58V72M29 65H43" />
        {/* Steam wisps */}
        <path d="M98 42C94 50 96 58 100 64" />
        <path d="M114 45C110 52 112 59 116 64" />
        {/* Pour stream */}
        <path d="M148 64C162 52 176 47 192 47" />
        <circle cx="138" cy="72" r="2" fill={color} stroke="none" />
        <circle cx="131" cy="79" r="2" fill={color} stroke="none" />
        <circle cx="122" cy="94" r="2.2" fill={color} stroke="none" />
        {/* Dripper cone with ribs */}
        <path d="M56 82H164L134 128H86L56 82Z" />
        <path d="M77 82L95 128" />
        <path d="M100 82L107 128" />
        <path d="M124 82L116 128" />
        <path d="M144 82L126 128" />
        <circle cx="114" cy="108" r="3" />
        {/* Cup + rim + handle */}
        <path d="M66 134H154" />
        <path d="M72 134V154C72 167 83 176 96 176H124C137 176 148 167 148 154V134" />
        <path d="M148 142H160C168 142 173 148 173 155C173 162 168 168 160 168H148" />
      </g>
    </svg>
  );
}

export function CompactPourIcon({ size = 56, color = "#FFFFFF" }) {
  return (
    <svg width={size} height={size} viewBox="0 0 80 80" fill="none" aria-hidden="true">
      <g stroke={color} strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M16 30H58L47 49H27L16 30Z" />
        <path d="M27 30L32 49M37 30V49M47 30L42 49" />
        <path d="M22 52H52V60C52 65 48 69 42 69H32C26 69 22 65 22 60V52Z" />
        <path d="M52 55H58C61 55 63 57 63 60C63 63 61 65 58 65H52" />
        <path d="M52 21C58 16 64 14 71 14" />
      </g>
    </svg>
  );
}

export function DripperIcon({ type = "v60", size = 34, color = "currentColor" }) {
  if (type === "origami") {
    return (
      <svg width={size} height={size} viewBox="0 0 36 36" fill="none" aria-hidden="true">
        <g stroke={color} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round">
          <path d="M6 8H30L25 26H11L6 8Z" />
          <path d="M12 8L14 26M18 8V26M24 8L22 26" />
        </g>
      </svg>
    );
  }
  if (type === "hario_switch") {
    return (
      <svg width={size} height={size} viewBox="0 0 36 36" fill="none" aria-hidden="true">
        <g stroke={color} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round">
          <path d="M7 7H29L21 22H15L7 7Z" />
          <circle cx="18" cy="27" r="3.5" />
        </g>
      </svg>
    );
  }
  return (
    <svg width={size} height={size} viewBox="0 0 36 36" fill="none" aria-hidden="true">
      <g stroke={color} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round">
        <path d="M7 8H29L24 27H12L7 8Z" />
        <path d="M11 27H25" />
      </g>
    </svg>
  );
}

export function GearCategoryIcon({ category, name = "", size = 32, color = "currentColor" }) {
  if (category === "dripper") {
    const lower = name.toLowerCase();
    const type = lower.includes("origami")
      ? "origami"
      : lower.includes("switch")
        ? "hario_switch"
        : "v60";
    return <DripperIcon type={type} size={size} color={color} />;
  }
  if (category === "grinder") {
    return (
      <svg width={size} height={size} viewBox="0 0 36 36" fill="none" aria-hidden="true">
        <g stroke={color} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round">
          <path d="M14 7H28" />
          <path d="M21 7V13" />
          <rect x="13" y="13" width="16" height="6" rx="1.5" />
          <path d="M17 19V28M12 28H22" />
        </g>
      </svg>
    );
  }
  if (category === "kettle") {
    return (
      <svg width={size} height={size} viewBox="0 0 36 36" fill="none" aria-hidden="true">
        <g stroke={color} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 14H25L27 28H10L12 14Z" />
          <path d="M14 14V11H23V14" />
          <path d="M11 22C7 22 6 19 6 15" />
          <path d="M26 17H29C31 17 31 24 28 24H26" />
        </g>
      </svg>
    );
  }
  if (category === "water") {
    return (
      <svg width={size} height={size} viewBox="0 0 36 36" fill="none" aria-hidden="true">
        <path
          d="M18 6C18 6 9 16.5 9 22.5C9 27.5 13 31 18 31C23 31 27 27.5 27 22.5C27 16.5 18 6 18 6Z"
          stroke={color}
          strokeWidth="2.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  return (
    <svg width={size} height={size} viewBox="0 0 36 36" fill="none" aria-hidden="true">
      <rect
        x="7"
        y="10"
        width="22"
        height="16"
        rx="3"
        stroke={color}
        strokeWidth="2.6"
      />
      <path d="M12 18H24" stroke={color} strokeWidth="2.6" strokeLinecap="round" />
    </svg>
  );
}

export function CupRatingIcon({ filled = false, size = 24 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 26 24" fill="none" aria-hidden="true">
      <path
        d="M4 5H22V13C22 17.5 18.5 20.5 13 20.5C7.5 20.5 4 17.5 4 13V5Z"
        fill={filled ? "#16140F" : "transparent"}
        stroke="#16140F"
        strokeWidth="2.6"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function SlidersIcon({ size = 22, color = "currentColor" }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <g stroke={color} strokeWidth="2.4" strokeLinecap="round">
        <path d="M4 8H20" />
        <circle cx="15" cy="8" r="2.5" fill="var(--paper)" />
        <path d="M4 16H20" />
        <circle cx="9" cy="16" r="2.5" fill="var(--paper)" />
      </g>
    </svg>
  );
}

export function CoffeeNavIcon({ size = 22 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <g stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M5 10H16V15C16 17.8 13.8 20 11 20H10C7.2 20 5 17.8 5 15V10Z" />
        <path d="M16 11.5H18C19.4 11.5 20.5 12.6 20.5 14C20.5 15.4 19.4 16.5 18 16.5H16" />
        <path d="M9 5V7.5M12.5 5V7.5" />
      </g>
    </svg>
  );
}

export function ClockIcon({ size = 22 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="8.5" stroke="currentColor" strokeWidth="2.2" />
      <path d="M12 7.5V12L15 14" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function UserIcon({ size = 22 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="8" r="3.8" stroke="currentColor" strokeWidth="2.2" />
      <path d="M5.5 20C5.5 16.4 8.4 14 12 14C15.6 14 18.5 16.4 18.5 20" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
    </svg>
  );
}

export function ArrowLeftIcon({ size = 20 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M19 12H5M11 6L5 12L11 18" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function ArrowRightIcon({ size = 20 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M5 12H19M13 6L19 12L13 18" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function CameraIcon({ size = 20 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M4 8C4 6.9 4.9 6 6 6H8.5L10 4H14L15.5 6H18C19.1 6 20 6.9 20 8V18C20 19.1 19.1 20 18 20H6C4.9 20 4 19.1 4 18V8Z" stroke="currentColor" strokeWidth="2.3" strokeLinejoin="round" />
      <circle cx="12" cy="13" r="3.5" stroke="currentColor" strokeWidth="2.3" />
    </svg>
  );
}

export function GalleryIcon({ size = 22 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="4" y="5" width="16" height="14" rx="3" stroke="currentColor" strokeWidth="2.2" />
      <circle cx="9" cy="10" r="1.5" fill="currentColor" />
      <path d="M5 17L10 12.5L13.5 15.5L16.5 13L19.5 16.5" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function FlipCameraIcon({ size = 22 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M17 7C15.6 5.4 13.5 4.5 11.2 4.7C7.5 5 4.7 8.1 4.7 11.8" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
      <path d="M15 7H18V4" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M7 17C8.4 18.6 10.5 19.5 12.8 19.3C16.5 19 19.3 15.9 19.3 12.2" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
      <path d="M9 17H6V20" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function SearchIcon({ size = 19 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="11" cy="11" r="6.5" stroke="currentColor" strokeWidth="2.4" />
      <path d="M16 16L20.5 20.5" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
    </svg>
  );
}

export function MicOffIcon({ size = 16 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M9 5C9 3.3 10.3 2 12 2C13.7 2 15 3.3 15 5V11" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" />
      <path d="M6 11C6 14.3 8.7 17 12 17C13.4 17 14.7 16.5 15.7 15.7" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" />
      <path d="M12 17V21M3 3L21 21" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" />
    </svg>
  );
}

export function CheckIcon({ size = 16, color = "currentColor" }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M5 13L10 18L19 7" stroke={color} strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function PlayIcon({ size = 18, color = "currentColor" }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M7 5L19 12L7 19V5Z" fill={color} />
    </svg>
  );
}

export function PlusCircleIcon({ size = 20, color = "currentColor" }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="8.5" stroke={color} strokeWidth="2.2" />
      <path d="M12 8.2V15.8M8.2 12H15.8" stroke={color} strokeWidth="2.3" strokeLinecap="round" />
    </svg>
  );
}

export function UploadIcon({ size = 20, color = "currentColor" }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M12 16V5M7.5 9.5L12 5L16.5 9.5" stroke={color} strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M5 17.5V19C5 19.6 5.4 20 6 20H18C18.6 20 19 19.6 19 19V17.5" stroke={color} strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function LogOutIcon({ size = 20, color = "currentColor" }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M10 4H6C4.9 4 4 4.9 4 6V18C4 19.1 4.9 20 6 20H10" stroke={color} strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M15 8L19.5 12L15 16" stroke={color} strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M19 12H9.5" stroke={color} strokeWidth="2.4" strokeLinecap="round" />
    </svg>
  );
}
