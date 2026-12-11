import { githubLink, sourceLabel, type Answer, type Source } from "../lib/api";
import { AnswerMarkdown } from "./answer-markdown";

export type Turn = { id: string; question: string; answer: Answer };

export function AnswerMessage({ turn, openSource, pin, pinned, canPin }: {
  turn: Turn;
  openSource: (source: Source) => void;
  pin: () => void;
  pinned: boolean;
  canPin: boolean;
}) {
  const { answer } = turn;
  return (
    <article className="turn">
      <div className="question-bubble">{turn.question}</div>
      <div className="answer-bubble">
        <div className="answer-header">
          <h3>{answer.route === "sql" ? "Expert finder" : "AskRepo"}</h3>
          {answer.conversation_context && <span>From this chat</span>}
          {answer.comparison && <span>{answer.comparison.base.slice(0, 8)} → {answer.comparison.head.slice(0, 8)}</span>}
          {!answer.off_topic && <button type="button" className="text-action pin-answer"
            disabled={pinned || !canPin} onClick={pin}>{pinned ? "Pinned" : "Pin answer"}</button>}
        </div>
        <AnswerMarkdown text={answer.answer} sources={answer.sources} turnId={turn.id} openSource={openSource} />
        {answer.sources.length > 0 && (
          <div className="sources">
            <h4>Sources</h4>
            <ul>
              {answer.sources.map((source) => {
                const href = githubLink(source.url);
                const kind = sourceLabel(source.kind);
                return (
                  <li key={source.n} id={"source-" + turn.id + "-" + source.n}>
                    {href ? (
                      <a href={href} target="_blank" rel="noreferrer" onClick={(event) => {
                        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                        event.preventDefault();
                        openSource(source);
                      }}>
                        {source.n}. {source.title || kind}
                      </a>
                    ) : <span>{source.n} · {source.title || kind}</span>}
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </div>
    </article>
  );
}
