"use client";

import { useState } from "react";
import ReactMarkdown from "react-markdown";

/** Model output as Markdown. Raw HTML is never rendered, and neither are remote images. */
export function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown disallowedElements={["img"]}>{text}</ReactMarkdown>
    </div>
  );
}

export default function SolutionTabs({ tabs }: { tabs: { label: string; content: string }[] }) {
  const [selected, setSelected] = useState<string | null>(null);
  if (tabs.length === 0) {
    return <p className="text-sm text-gray-500">No solution saved yet.</p>;
  }
  // Until one is picked, show the latest.
  const active = tabs.find((tab) => tab.label === selected) ?? tabs[tabs.length - 1];

  return (
    <div>
      <div className="flex flex-wrap gap-1">
        {tabs.map((tab) => (
          <button
            key={tab.label}
            onClick={() => setSelected(tab.label)}
            className={`cursor-pointer rounded-t-md border px-3 py-1.5 text-sm ${
              tab === active ? "border-accent font-semibold text-accent" : "border-gray-300 text-gray-600"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div className="max-h-96 overflow-y-auto rounded-b-md border border-gray-200 bg-white p-3">
        <Markdown text={active.content} />
      </div>
    </div>
  );
}
