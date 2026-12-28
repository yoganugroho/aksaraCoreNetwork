/** Stands in for a logo in the header when the page's hero already shows the name. */
export default function LetterMark({ name }: { name: string }) {
  return (
    <span
      aria-hidden
      className="flex h-10 w-10 items-center justify-center rounded-md border border-border-subtle bg-surface font-serif text-xl font-semibold text-text sm:h-12 sm:w-12"
    >
      {name.charAt(0).toUpperCase()}
    </span>
  );
}
