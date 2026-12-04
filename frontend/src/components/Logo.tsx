/** Four squares, like the HotBlocks mark, in this tool's blue. */
export default function Logo({ size = 22 }: { size?: number }) {
  return (
    <svg viewBox="0 0 16 16" width={size} height={size} aria-hidden="true">
      <rect x="1" y="1" width="6" height="6" rx="1" fill="#b9d6f7" />
      <rect x="9" y="1" width="6" height="6" rx="1" fill="#257de0" />
      <rect x="1" y="9" width="6" height="6" rx="1" fill="#7fb2ee" />
      <rect x="9" y="9" width="6" height="6" rx="1" fill="#164f91" />
    </svg>
  );
}
