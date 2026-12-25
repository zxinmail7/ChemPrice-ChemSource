import React from 'react'

function renderInline(text, { onCiteClick } = {}) {
  const parts = String(text || '').split(/(\*\*[^*]+\*\*|`[^`]+`|\[\d+\])/g)
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={i}>{part.slice(2, -2)}</strong>
    }
    if (part.startsWith('`') && part.endsWith('`')) {
      return <code key={i}>{part.slice(1, -1)}</code>
    }
    if (/^\[\d+\]$/.test(part)) {
      const idx = Number(part.slice(1, -1))
      return (
        <button
          key={i}
          type="button"
          className="cite-badge"
          onClick={(e) => {
            e.stopPropagation()
            if (onCiteClick) onCiteClick(idx)
          }}
          title={`查看参考依据 ${part}`}
        >
          {part}
        </button>
      )
    }
    return <React.Fragment key={i}>{part}</React.Fragment>
  })
}

export default function RichMarkdown({ text, onCiteClick }) {
  if (!text) return null
  const lines = String(text).replace(/\r\n/g, '\n').split('\n')
  const blocks = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i]
    if (!line.trim()) {
      i += 1
      continue
    }

    // Markdown table
    if (
      line.trim().startsWith('|') &&
      i + 1 < lines.length &&
      /^\s*\|?[\s:-]+\|/.test(lines[i + 1])
    ) {
      const parseRow = (row) =>
        row
          .trim()
          .replace(/^\|/, '')
          .replace(/\|$/, '')
          .split('|')
          .map((c) => c.trim())
      const headers = parseRow(line)
      i += 2
      const rows = []
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        rows.push(parseRow(lines[i]))
        i += 1
      }
      blocks.push(
        <div className="table-wrap" key={`tbl-${i}`}>
          <table className="data-table">
            <thead>
              <tr>
                {headers.map((h, idx) => (
                  <th key={idx}>{renderInline(h, { onCiteClick })}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, rIdx) => (
                <tr key={rIdx}>
                  {headers.map((_, cIdx) => (
                    <td key={cIdx}>{renderInline(r[cIdx] || '', { onCiteClick })}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )
      continue
    }

    // Headings
    const headingMatch = line.match(/^(#{1,3})\s+(.+)/)
    if (headingMatch) {
      const level = headingMatch[1].length
      const Tag = level === 1 ? 'h3' : level === 2 ? 'h4' : 'h5'
      blocks.push(
        <Tag key={`h-${i}`} className="md-heading">
          {renderInline(headingMatch[2], { onCiteClick })}
        </Tag>
      )
      i += 1
      continue
    }

    // Blockquote
    if (line.trim().startsWith('>')) {
      const quoteLines = []
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''))
        i += 1
      }
      blocks.push(
        <blockquote key={`q-${i}`} className="md-quote">
          {quoteLines.map((ql, idx) => (
            <p key={idx}>{renderInline(ql, { onCiteClick })}</p>
          ))}
        </blockquote>
      )
      continue
    }

    // Numbered list
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = []
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ''))
        i += 1
      }
      blocks.push(
        <ol key={`ol-${i}`} className="md-ol">
          {items.map((it, idx) => (
            <li key={idx}>{renderInline(it, { onCiteClick })}</li>
          ))}
        </ol>
      )
      continue
    }

    // Bullet list
    if (/^\s*[-*•]\s+/.test(line)) {
      const items = []
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*•]\s+/, ''))
        i += 1
      }
      blocks.push(
        <ul key={`ul-${i}`} className="md-ul">
          {items.map((it, idx) => (
            <li key={idx}>{renderInline(it, { onCiteClick })}</li>
          ))}
        </ul>
      )
      continue
    }

    // Paragraph
    const paraLines = []
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].trim().startsWith('|') &&
      !lines[i].trim().startsWith('>') &&
      !/^(#{1,3})\s+/.test(lines[i]) &&
      !/^\s*(\d+\.|[-*•])\s+/.test(lines[i])
    ) {
      paraLines.push(lines[i])
      i += 1
    }
    blocks.push(
      <p key={`p-${i}`} className="md-para">
        {paraLines.map((pl, idx) => (
          <React.Fragment key={idx}>
            {idx > 0 && <br />}
            {renderInline(pl, { onCiteClick })}
          </React.Fragment>
        ))}
      </p>
    )
  }

  return <div className="rich-text">{blocks}</div>
}
