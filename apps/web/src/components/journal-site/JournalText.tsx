import { textBlocks } from './format';

/** A journal's own words: plain text, with typed lists shown as real ones. */
export default function JournalText({ body, className }: { body: string; className: string }) {
  return (
    <div className={`${className} max-w-prose space-y-3 text-base leading-relaxed text-text`}>
      {textBlocks(body).map((b, i) =>
        b.kind === 'text' ? (
          <p key={i} className="whitespace-pre-wrap">{b.text}</p>
        ) : b.kind === 'bullets' ? (
          <ul key={i} className="list-disc space-y-1.5 pl-6">
            {b.items.map((item, n) => <li key={n}>{item.text}</li>)}
          </ul>
        ) : (
          <ol key={i} className="list-decimal space-y-1.5 pl-6">
            {b.items.map((item, n) => <li key={n} value={item.number}>{item.text}</li>)}
          </ol>
        ),
      )}
    </div>
  );
}
