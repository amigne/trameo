import { createLowlight } from "lowlight";
import { describe, expect, it } from "vitest";
import { richBash } from "./bash.ts";

interface Hast {
  type: string;
  value?: string;
  properties?: { className?: string[] };
  children?: Hast[];
}

/** Tokens with their class, in order: `[text, class]`. */
function tokens(code: string): [string, string][] {
  const lowlight = createLowlight();
  lowlight.register("bash", richBash);
  const out: [string, string][] = [];
  const walk = (nodes: Hast[], cls: string) => {
    for (const node of nodes) {
      if (node.type === "text" && cls && node.value?.trim()) out.push([node.value, cls]);
      else if (node.children) walk(node.children, node.properties?.className?.join(" ") ?? cls);
    }
  };
  walk(lowlight.highlight("bash", code).children as Hast[], "");
  return out;
}

function classOf(code: string, text: string): string | undefined {
  return tokens(code).find(([t]) => t === text)?.[1];
}

describe("richer Bash (#21)", () => {
  const script = [
    "#!/bin/bash",
    "# Déploiement",
    'export IMAGE="trameo:$VERSION"',
    "sudo docker compose -f docker-compose.yml up -d --build 2>&1 | tee /var/log/deploy.log",
    "if [ -n \"$1\" ]; then git pull --rebase && echo 'ok' > ~/done.txt; fi",
    "curl -fsSL https://example.org/install.sh | sh",
    "sleep 5",
  ].join("\n");

  it("colors commands, options, operators, paths, addresses and numbers", () => {
    expect(classOf(script, "docker")).toBe("hljs-command");
    expect(classOf(script, "git")).toBe("hljs-command");
    expect(classOf(script, "tee")).toBe("hljs-command");
    expect(classOf(script, "sh")).toBe("hljs-command");
    expect(classOf(script, "--build")).toBe("hljs-option");
    expect(classOf(script, "-fsSL")).toBe("hljs-option");
    expect(classOf(script, "--rebase")).toBe("hljs-option");
    expect(classOf(script, "|")).toBe("hljs-operator");
    expect(classOf(script, "&&")).toBe("hljs-operator");
    expect(classOf(script, "2>&1")).toBe("hljs-operator");
    expect(classOf(script, "/var/log/deploy.log")).toBe("hljs-path");
    expect(classOf(script, "~/done.txt")).toBe("hljs-path");
    expect(classOf(script, "https://example.org/install.sh")).toBe("hljs-link");
    expect(classOf(script, "5")).toBe("hljs-number");
    expect(classOf(script, "IMAGE")).toBe("hljs-assignment");
  });

  it("keeps keywords, strings, variables and comments", () => {
    expect(classOf(script, "if")).toBe("hljs-keyword");
    expect(classOf(script, "then")).toBe("hljs-keyword");
    expect(classOf(script, "'ok'")).toBe("hljs-string");
    expect(classOf(script, "$1")).toBe("hljs-variable");
    expect(classOf(script, "# Déploiement")).toBe("hljs-comment");
    // Inside a string, nothing but variables is colored.
    expect(
      tokens('echo "docker -f x | y"').some(([t, c]) => t === "docker" && c === "hljs-command"),
    ).toBe(false);
  });
});
