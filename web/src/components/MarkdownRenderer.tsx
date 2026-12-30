import React from 'react';
import { cn } from '@/utils/format';

interface MarkdownRendererProps {
  content: string;
  onCitationClick?: (citationId: number) => void;
  className?: string;
}

/**
 * Renders inline markdown formatting (bold, italic, inline code, links) and clickable
 * citation badges such as [1], [2, 3], or [1][4].
 */
function renderInline(
  text: string,
  onCitationClick?: (id: number) => void,
  keyPrefix = 'in',
): React.ReactNode[] {
  // Split by markdown links, inline code, bold, italic, and citation groups [1] / [1, 2]
  const tokenRegex =
    /(\[[^\]]+\]\([^)]+\)|`[^`]+`|\*\*[^*]+\*\*|\*[^*\n]+\*|\[\d+(?:\s*,\s*\d+)*\])/g;
  const parts = text.split(tokenRegex);

  const nodes: React.ReactNode[] = [];
  parts.forEach((part, idx) => {
    if (!part) return;
    const key = `${keyPrefix}-${idx}`;

    // Citation token like [1] or [1, 3]
    const citeMatch = part.match(/^\[(\d+(?:\s*,\s*\d+)*)\]$/);
    if (citeMatch) {
      const ids = citeMatch[1]
        .split(',')
        .map((s) => Number(s.trim()))
        .filter((n) => !Number.isNaN(n));
      nodes.push(
        <span key={key} className="inline-flex items-baseline gap-0.5 mx-0.5 align-baseline">
          {ids.map((cid) => (
            <button
              key={`${key}-c-${cid}`}
              type="button"
              onClick={() => onCitationClick?.(cid)}
              title={`View source [${cid}]`}
              className="inline-flex items-center justify-center min-w-[1.25rem] h-[1.15rem] px-1 text-[11px] font-semibold font-mono leading-none rounded bg-blue-50 text-[#1A73E8] border border-blue-200/80 hover:bg-[#1A73E8] hover:text-white hover:border-[#1A73E8] transition-colors cursor-pointer -translate-y-[1px]"
            >
              {cid}
            </button>
          ))}
        </span>,
      );
      return;
    }

    // Markdown link [label](url)
    const linkMatch = part.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
    if (linkMatch) {
      nodes.push(
        <a
          key={key}
          href={linkMatch[2]}
          target="_blank"
          rel="noopener noreferrer"
          className="text-[#1A73E8] underline decoration-blue-300 underline-offset-2 hover:decoration-[#1A73E8] font-medium"
        >
          {linkMatch[1]}
        </a>,
      );
      return;
    }

    // Inline code
    if (part.startsWith('`') && part.endsWith('`')) {
      nodes.push(
        <code
          key={key}
          className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-800 font-mono text-[0.86em] border border-slate-200/70"
        >
          {part.slice(1, -1)}
        </code>,
      );
      return;
    }

    // Bold
    if (part.startsWith('**') && part.endsWith('**')) {
      nodes.push(
        <strong key={key} className="font-semibold text-slate-900">
          {renderInline(part.slice(2, -2), onCitationClick, `${key}-b`)}
        </strong>,
      );
      return;
    }

    // Italic
    if (part.startsWith('*') && part.endsWith('*')) {
      nodes.push(
        <em key={key} className="italic text-slate-700">
          {renderInline(part.slice(1, -1), onCitationClick, `${key}-i`)}
        </em>,
      );
      return;
    }

    nodes.push(<React.Fragment key={key}>{part}</React.Fragment>);
  });

  return nodes;
}

export const MarkdownRenderer: React.FC<MarkdownRendererProps> = ({
  content,
  onCitationClick,
  className,
}) => {
  if (!content) return null;

  const lines = content.replace(/\r\n/g, '\n').split('\n');
  const blocks: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
      blocks.push(<hr key={`hr-${i}`} className="my-5 border-slate-200" />);
      i += 1;
      continue;
    }

    // Headings
    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const text = headingMatch[2];
      if (level <= 2) {
        blocks.push(
          <h3
            key={`h-${i}`}
            className="font-display text-lg font-semibold text-slate-900 mt-6 mb-2.5"
          >
            {renderInline(text, onCitationClick, `h-${i}`)}
          </h3>,
        );
      } else {
        blocks.push(
          <h4
            key={`h-${i}`}
            className="font-display text-[15px] font-semibold text-slate-900 mt-5 mb-2"
          >
            {renderInline(text, onCitationClick, `h-${i}`)}
          </h4>,
        );
      }
      i += 1;
      continue;
    }

    // Blockquote
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      blocks.push(
        <blockquote
          key={`bq-${i}`}
          className="my-4 pl-4 border-l-[3px] border-[#1A73E8]/70 bg-slate-50/70 py-2.5 pr-4 rounded-r-lg text-slate-700 italic text-[15px] leading-relaxed"
        >
          {renderInline(quoteLines.join(' '), onCitationClick, `bq-${i}`)}
        </blockquote>,
      );
      continue;
    }

    // Unordered list
    if (/^[-*•]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*•]\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ul key={`ul-${i}`} className="my-3.5 space-y-2 pl-5 list-disc marker:text-slate-400">
          {items.map((item, idx) => (
            <li key={`li-${i}-${idx}`} className="text-[15.5px] leading-[1.7] text-slate-700 pl-1">
              {renderInline(item, onCitationClick, `ul-${i}-${idx}`)}
            </li>
          ))}
        </ul>,
      );
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ol key={`ol-${i}`} className="my-3.5 space-y-2 pl-5 list-decimal marker:text-slate-500 marker:font-medium">
          {items.map((item, idx) => (
            <li key={`oli-${i}-${idx}`} className="text-[15.5px] leading-[1.7] text-slate-700 pl-1">
              {renderInline(item, onCitationClick, `ol-${i}-${idx}`)}
            </li>
          ))}
        </ol>,
      );
      continue;
    }

    // Paragraph (gather consecutive normal lines)
    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() !== '' &&
      !/^(#{1,4}\s+|[-*•]\s+|\d+\.\s+|>|-{3,}|\*{3,})/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    blocks.push(
      <p key={`p-${i}`} className="text-[15.5px] leading-[1.75] text-slate-700 my-3.5 first:mt-0 last:mb-0">
        {renderInline(paraLines.join(' '), onCitationClick, `p-${i}`)}
      </p>,
    );
  }

  return <div className={cn('editorial-prose', className)}>{blocks}</div>;
};
