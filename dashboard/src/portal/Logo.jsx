// The RegTrack mark: a shield (compliance) holding a check (approved / in force) on an indigo-to-cyan tile, with a
// spark for the intelligence (AI) side. One drawing for the sidebar, the login page and the browser tab
// (public/favicon.svg is the same shapes).
let uid = 0;

export default function Logo({ size = 40, className = "" }) {
  const id = `rtlogo${(uid += 1)}`;
  return (
    <svg className={`logo ${className}`} width={size} height={size} viewBox="0 0 48 48" role="img" aria-label="RegTrack">
      <defs>
        <linearGradient id={`${id}t`} x1="4" y1="2" x2="44" y2="46" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#6366f1" />
          <stop offset=".55" stopColor="#2563eb" />
          <stop offset="1" stopColor="#0891b2" />
        </linearGradient>
        <linearGradient id={`${id}s`} x1="24" y1="9" x2="24" y2="40" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#fff" stopOpacity=".34" />
          <stop offset="1" stopColor="#fff" stopOpacity=".1" />
        </linearGradient>
      </defs>
      <rect width="48" height="48" rx="13" fill={`url(#${id}t)`} />
      <path d="M24 8.5 36.5 13v9.6c0 8.4-5.3 14.3-12.5 16.9-7.2-2.6-12.5-8.5-12.5-16.9V13Z"
        fill={`url(#${id}s)`} stroke="#fff" strokeWidth="2.2" strokeLinejoin="round" />
      <path d="m17.6 24.2 4.6 4.6 8.4-9" fill="none" stroke="#fff" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M38.5 5.5c.5 2.3 1.2 3 3.5 3.5-2.3.5-3 1.2-3.5 3.5-.5-2.3-1.2-3-3.5-3.5 2.3-.5 3-1.2 3.5-3.5Z" fill="#a5f3fc" />
    </svg>
  );
}
