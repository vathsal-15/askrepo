import type { PhrasingContent, Root } from "mdast";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { SKIP, visit } from "unist-util-visit";
import { githubLink, type Source } from "../lib/api";

const citation = /\[(\d+(?:,\s*\d+)*)\]/g;

function citationLinks(prefix: string, sources: Source[]) {
  const allowed = new Set(sources.map((source) => source.n));

  return () => (tree: Root) => {
    visit(tree, (node, index, parent) => {
      if (node.type === "link" || node.type === "linkReference") return SKIP;
      if (node.type !== "text" || index === undefined || !parent) return;

      const children: PhrasingContent[] = [];
      let cursor = 0;

      for (const match of node.value.matchAll(citation)) {
        const ids = match[1].split(",").map(Number).filter((id) => allowed.has(id));
        if (!ids.length) continue;

        if (match.index > cursor) children.push({ type: "text", value: node.value.slice(cursor, match.index) });
        for (const id of ids) {
          children.push({
            type: "link",
            url: prefix + id,
            children: [{ type: "text", value: String(id) }],
          });
        }
        cursor = match.index + match[0].length;
      }
      if (!children.length) return;
      if (cursor < node.value.length) children.push({ type: "text", value: node.value.slice(cursor) });
      const siblings = parent.children as PhrasingContent[];
      siblings.splice(index, 1, ...children);
      return [SKIP, index + children.length];
    });
  };
}

export function AnswerMarkdown({ text, sources = [], turnId, openSource }: {
  text: string; sources?: Source[]; turnId?: string; openSource?: (source: Source) => void;
}) {
  const prefix = "#source-" + (turnId || "") + "-";
  const links = new Map(sources.map((source) => [prefix + source.n, source]));

  return (
    <div className="answer-markdown">
      <Markdown
        skipHtml
        disallowedElements={["img"]}
        remarkPlugins={[remarkGfm, citationLinks(prefix, sources)]}
        components={{
          a({ href, children }) {
            const source = href && links.get(href);
            if (source) return <a className="citation" href={href} aria-label={"Preview source " + source.n}
              onClick={(event) => {
                if (!openSource) return;
                event.preventDefault();
                openSource(source);
              }}>{children}</a>;

            const link = githubLink(href ?? null);
            if (link) return <a href={link} target="_blank" rel="noreferrer">{children}</a>;
            return <span>{children}</span>;
          },
          table({ children }) {
            return <div className="answer-table"><table>{children}</table></div>;
          },
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}
