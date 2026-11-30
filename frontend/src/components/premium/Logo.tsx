/** Official Modern Algos logo (public/brand). The full logo has dark sub-text, so it
 *  sits on a white badge in dark mode to stay legible. */
export function LogoMark({ size = 36 }: { size?: number }) {
  return <img src="/brand/modern-algos-mark.png" width={size} height={size} alt="Modern Algos" className="object-contain" />;
}

export function Logo({ compact = false, className = "" }: { compact?: boolean; className?: string }) {
  if (compact) return <LogoMark />;
  return (
    <div className={`rounded-xl bg-white px-2.5 py-2 ring-1 ring-black/5 ${className}`}>
      <img src="/brand/modern-algos-logo.png" alt="Modern Algos — A Nvest Group Company" className="h-auto w-full" />
    </div>
  );
}
