import { useEffect, useRef, useState } from "react";
import { AnswerMarkdown } from "./answer-markdown";

export function StreamingAnswer({ text, onReveal }: { text: string; onReveal: () => void }) {
  const [visible, setVisible] = useState("");
  const revealed = useRef(0);
  const lastFrame = useRef(-Infinity);

  useEffect(() => {
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    // Slice by code points so the preview never renders half of a surrogate pair.
    const letters = Array.from(text);
    const stride = Math.max(2, Math.ceil((letters.length - revealed.current) / 12));
    let frame = 0;

    function tick(now: number) {
      if (now - lastFrame.current >= 28) {
        lastFrame.current = now;
        revealed.current = Math.min(revealed.current + stride, letters.length);
        setVisible(letters.slice(0, revealed.current).join(""));
      }
      if (revealed.current < letters.length) frame = requestAnimationFrame(tick);
    }

    function schedule() {
      cancelAnimationFrame(frame);
      if (motion.matches) {
        revealed.current = letters.length;
        setVisible(text);
      } else if (revealed.current < letters.length) {
        frame = requestAnimationFrame(tick);
      }
    }

    schedule();
    motion.addEventListener("change", schedule);
    return () => {
      cancelAnimationFrame(frame);
      motion.removeEventListener("change", schedule);
    };
  }, [text]);

  useEffect(() => {
    if (visible) onReveal();
  }, [visible, onReveal]);

  return visible ? (
    <div className="streaming-copy">
      <AnswerMarkdown text={visible} />
    </div>
  ) : null;
}
