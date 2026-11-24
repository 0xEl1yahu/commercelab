import { ESLint } from "eslint";
import { expect, it } from "vitest";

it("enforces the shop colour rule in JSX", async () => {
  const lint = new ESLint();
  for (const [attribute, expected] of [
    ['className="text-[#424245]"', 1],
    ['className={active && "bg-[rgb(20,30,40)]"}', 1],
    ['style={{ color: "#424245" }}', 1],
    ['style={{ color: active ? "#424245" : "var(--color-ink)" }}', 1],
    ['style={{ filter: "url(#abc)" }}', 0],
    ['className={cva("text-[hsl(0,0%,10%)]")}', 1],
    ['style={{ color: "var(--color-ink-2)" }}', 0],
    ['className="text-ink-2 aspect-[16/9]"', 0],
  ] as const) {
    const [result] = await lint.lintText('export const Example = () => <div ' + attribute + ' />', {
      filePath: "components/example.tsx",
    });
    expect(result.messages.filter(m => m.ruleId === "storefront/no-literal-colours"), attribute).toHaveLength(expected);
  }
}, 30_000);
