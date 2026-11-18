import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Safe markdown (no raw HTML) styled to match the app. */
export function Markdown({ children }: { children: string }) {
  return (
    <div className="prose-report text-sm leading-relaxed">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: (p) => <h2 className="mt-4 mb-2 text-lg font-semibold" {...p} />,
          h2: (p) => <h3 className="mt-4 mb-2 text-base font-semibold" {...p} />,
          h3: (p) => <h4 className="mt-3 mb-1 font-semibold" {...p} />,
          p: (p) => <p className="my-2" {...p} />,
          ul: (p) => <ul className="my-2 list-disc space-y-1 pl-5" {...p} />,
          ol: (p) => <ol className="my-2 list-decimal space-y-1 pl-5" {...p} />,
          a: (p) => (
            <a
              className="text-blue-600 underline dark:text-blue-400"
              target="_blank"
              rel="noreferrer"
              {...p}
            />
          ),
          hr: () => <hr className="my-4" />,
          table: (p) => (
            <div className="my-2 overflow-x-auto">
              <table className="w-full text-left text-xs" {...p} />
            </div>
          ),
          th: (p) => <th className="border-b px-2 py-1 font-medium" {...p} />,
          td: (p) => <td className="border-b px-2 py-1" {...p} />,
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
