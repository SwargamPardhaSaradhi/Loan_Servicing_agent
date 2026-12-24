import React from 'react';

function renderInline(str, keyPrefix) {
  const parts = [];
  const regex = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*)/g;
  let last = 0;
  let m;
  let idx = 0;
  while ((m = regex.exec(str)) !== null) {
    if (m.index > last) {
      parts.push(str.slice(last, m.index));
    }
    const tok = m[0];
    if (tok.startsWith('**') && tok.endsWith('**')) {
      parts.push(<strong key={`${keyPrefix}-b-${idx++}`}>{tok.slice(2, -2)}</strong>);
    } else if (tok.startsWith('`') && tok.endsWith('`')) {
      parts.push(<code key={`${keyPrefix}-c-${idx++}`}>{tok.slice(1, -1)}</code>);
    } else if (tok.startsWith('*') && tok.endsWith('*')) {
      parts.push(<em key={`${keyPrefix}-i-${idx++}`}>{tok.slice(1, -1)}</em>);
    }
    last = m.index + tok.length;
  }
  if (last < str.length) {
    parts.push(str.slice(last));
  }
  return parts;
}

export default function MessageText({ text }) {
  if (!text) return null;
  const lines = String(text).split('\n');
  const blocks = [];
  let listBuf = [];

  const flushList = (keyIdx) => {
    if (listBuf.length > 0) {
      blocks.push(
        <ul key={`ul-${keyIdx}`} style={{ margin: '6px 0 8px 18px', padding: 0, display: 'grid', gap: 4 }}>
          {listBuf.map((item, j) => (
            <li key={j} style={{ lineHeight: 1.5 }}>{renderInline(item, `li-${keyIdx}-${j}`)}</li>
          ))}
        </ul>
      );
      listBuf = [];
    }
  };

  lines.forEach((rawLine, i) => {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      flushList(i);
      return;
    }
    if (/^###\s+/.test(trimmed)) {
      flushList(i);
      blocks.push(
        <div key={`h-${i}`} style={{ fontWeight: 700, fontSize: 13.5, marginTop: 10, marginBottom: 4, color: 'var(--accent)' }}>
          {renderInline(trimmed.replace(/^###\s+/, ''), `h-${i}`)}
        </div>
      );
      return;
    }
    if (/^[•\-*]\s+/.test(trimmed)) {
      listBuf.push(trimmed.replace(/^[•\-*]\s+/, ''));
      return;
    }
    flushList(i);
    blocks.push(
      <p key={`p-${i}`} style={{ margin: i === 0 ? '0 0 4px 0' : '3px 0', lineHeight: 1.55 }}>
        {renderInline(trimmed, `p-${i}`)}
      </p>
    );
  });
  flushList(lines.length);

  return <div className="msg-formatted">{blocks}</div>;
}
