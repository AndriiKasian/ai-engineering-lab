import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Markdown } from "./Markdown";

afterEach(() => {
  cleanup();
});

function html(text: string): { root: HTMLElement; markup: string } {
  const { container } = render(<Markdown text={text} />);
  return { root: container, markup: container.innerHTML };
}

describe("supported Markdown", () => {
  it("renders paragraphs, emphasis and inline code", () => {
    const { root } = html("One *two* **three** `four`\n\nSecond paragraph.");
    expect(root.querySelectorAll("p")).toHaveLength(2);
    expect(root.querySelector("em")?.textContent).toBe("two");
    expect(root.querySelector("strong")?.textContent).toBe("three");
    expect(root.querySelector("code")?.textContent).toBe("four");
    expect(root.querySelector("pre")).toBeNull();
  });

  it("renders ordered and unordered lists", () => {
    const { root } = html("- a\n- b\n\n1. x\n2. y\n3. z");
    expect(root.querySelectorAll("ul > li")).toHaveLength(2);
    expect(root.querySelectorAll("ol > li")).toHaveLength(3);
  });

  it("renders a code block as preformatted text, markup inside it untouched", () => {
    const { root } = html("```ts\nconst a = <b>1</b>;\n  indented\n```");
    const code = root.querySelector("pre > code");
    expect(code?.textContent).toBe("const a = <b>1</b>;\n  indented\n");
    expect(root.querySelector("b")).toBeNull();
  });

  it("renders headings below the page's own headings, never as h1 or h2", () => {
    const { root } = html(
      "# One\n## Two\n### Three\n#### Four\n##### Five\n###### Six",
    );
    expect(root.querySelector("h1, h2")).toBeNull();
    const levels = [...root.querySelectorAll("h3, h4, h5, h6")].map(
      (h) => h.tagName,
    );
    expect(levels).toEqual(["H3", "H3", "H4", "H5", "H6", "H6"]);
    expect(root.textContent).toContain("One");
  });

  it("renders a link as an external, opener-free link", () => {
    const { root } = html(
      "See [the docs](https://example.com/a?b=1#c) and <https://example.org>.",
    );
    const links = [...root.querySelectorAll("a")];
    expect(links.map((a) => a.getAttribute("href"))).toEqual([
      "https://example.com/a?b=1#c",
      "https://example.org",
    ]);
    for (const a of links) {
      expect(a.getAttribute("target")).toBe("_blank");
      const rel = a.getAttribute("rel") ?? "";
      expect(rel).toContain("noopener");
      expect(rel).toContain("noreferrer");
    }
    expect(
      html(
        "[mail](mailto:someone@example.com) [http](http://example.com)",
      ).root.querySelectorAll("a"),
    ).toHaveLength(2);
  });

  it("keeps a line break and never fails on empty text", () => {
    expect(html("a  \nb").root.querySelector("br")).not.toBeNull();
    expect(html("").markup).not.toContain("<p");
  });
});

describe("unsafe content", () => {
  it("shows raw HTML as text and creates no element from it", () => {
    const payload =
      '<script>alert(1)</script><iframe src="https://evil.example"></iframe><style>*{display:none}</style><div onclick="x()">d</div><b onmouseover="y()">b</b><svg onload="z()"></svg>';
    const { root } = html(`before ${payload} after`);
    expect(
      root.querySelector("script, iframe, style, b, svg, form, object, embed"),
    ).toBeNull();
    expect(
      root.querySelector("[onclick], [onmouseover], [onload], [onerror]"),
    ).toBeNull();
    expect(root.querySelectorAll("div")).toHaveLength(1); // only the renderer's own wrapper
    expect(root.textContent).toContain("<script>alert(1)</script>");
    expect(root.textContent).toContain(
      '<iframe src="https://evil.example"></iframe>',
    );
  });

  it("shows raw HTML in a block as text too", () => {
    const { root } = html(
      '<div class="x">\n<img src="https://evil.example/p.png" onerror="alert(1)">\n</div>',
    );
    expect(root.querySelector("img")).toBeNull();
    expect(root.querySelector("[onerror], .x")).toBeNull();
    expect(root.textContent).toContain("onerror");
  });

  it("drops the destination of every unsafe link and keeps its text", () => {
    const links = [
      "javascript:alert(1)",
      "JavaScript:alert(1)",
      "  javascript:alert(1)",
      "java\tscript:alert(1)",
      "&#106;avascript:alert(1)",
      "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
      "vbscript:msgbox(1)",
      "file:///etc/passwd",
      "blob:https://example.com/x",
      "ftp://example.com/x",
      "//evil.example/x",
      "/relative/path",
      "relative/path",
      "#fragment",
      "?q=1",
      "http://",
    ];
    for (const target of links) {
      const { root } = html(`[click me](<${target}>)`);
      expect(root.querySelector("a"), target).toBeNull();
      expect(root.querySelector("[href]"), target).toBeNull();
      expect(root.textContent, target).toContain("click me");
    }
  });

  it("drops the destination of an unsafe reference or autolink", () => {
    const { root } = html(
      "[ref][1] and <javascript:alert(1)>\n\n[1]: javascript:alert(2)",
    );
    expect(root.querySelector("[href]")).toBeNull();
    expect(root.innerHTML).not.toContain('javascript:alert(2)"');
  });

  it("never loads an image: only its description is shown", () => {
    const { root, markup } = html(
      '![a diagram](https://evil.example/track.png "t") ![](https://evil.example/empty.png) ![x](javascript:alert(1))',
    );
    expect(root.querySelector("img, picture, source, video, audio")).toBeNull();
    expect(markup).not.toContain("evil.example");
    expect(markup).not.toContain("src=");
    expect(root.textContent).toContain("[image: a diagram]");
    expect(root.textContent).toContain("[image: x]");
  });

  it("renders what it does not support as plain content", () => {
    const { root } = html(
      "> quoted\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n---\n\n~~gone~~",
    );
    expect(root.querySelector("blockquote, table, hr, del, s")).toBeNull();
    expect(root.textContent).toContain("quoted");
    expect(root.textContent).toContain("a");
  });

  it("does not let a long unbroken text or a deep structure break out", () => {
    const { root } = html(`${"x".repeat(5000)}\n\n${"- ".repeat(30)}deep`);
    expect(root.querySelectorAll("li").length).toBeGreaterThan(0);
    expect(root.textContent).toContain("x".repeat(5000));
  });
});

describe("text that is still arriving", () => {
  it("renders what parses of an unfinished construct, and the rest as text", () => {
    expect(html("**bold but not ye").root.textContent).toContain(
      "bold but not ye",
    );
    const fence = html("```js\nlet a = 1;\nlet b =");
    expect(fence.root.querySelector("pre > code")?.textContent).toContain(
      "let b =",
    );
    const link = html("A [partial link](https://exa");
    expect(link.root.textContent).toContain("partial link");
    expect(link.root.querySelector("script")).toBeNull();
    const list = html("- one\n- tw");
    expect(list.root.querySelectorAll("li")).toHaveLength(2);
  });

  it("never throws on any prefix of a hostile document", () => {
    const document =
      "# T\n\n[a](javascript:alert(1)) <img src=x onerror=1> ![i](http://e/x.png)\n\n```\n<script>1</script>\n```\n";
    for (let end = 0; end <= document.length; end++) {
      const { root } = html(document.slice(0, end));
      expect(
        root.querySelector("script, img, [onerror], [href^='javascript']"),
      ).toBeNull();
      cleanup();
    }
  });
});
