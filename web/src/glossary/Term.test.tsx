import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { Term, TermNotes } from "./Term";

const note = () => screen.queryByRole("tooltip");

test("the note of a term opens while the pointer rests on its label, and the page says nothing before", async () => {
  const user = userEvent.setup();
  render(
    <TermNotes>
      <Term k="ttm_pe_ratio">P/E (TTM)</Term>
    </TermNotes>,
  );
  const label = screen.getByText("P/E (TTM)"); // the open note repeats the term as its heading
  expect(note()).toBeNull();
  expect(document.body.textContent).toBe("P/E (TTM)");

  await user.hover(label);
  const shown = await screen.findByRole("tooltip");
  expect(shown.textContent).toContain("市盈率");
  expect(shown.textContent).toContain("怎么看");
  expect(shown.textContent).toContain("怎么算市值 ÷ 最近 4 个季度净利润之和。");

  await user.unhover(label);
  await waitFor(() => expect(note()).toBeNull());
});

test("the keyboard opens the same note, and Escape closes it", async () => {
  const user = userEvent.setup();
  render(
    <TermNotes>
      <Term k="coverage">Coverage</Term>
    </TermNotes>,
  );
  await user.tab();
  const shown = await screen.findByRole("tooltip");
  for (const level of ["Full", "Partial", "Stale", "None"]) expect(shown.textContent).toContain(level);

  await user.keyboard("{Escape}");
  await waitFor(() => expect(note()).toBeNull());
});

test("a button can carry the note and keep its own action", async () => {
  const user = userEvent.setup();
  let clicks = 0;
  render(
    <TermNotes>
      <Term k="roe_pct" asChild extra={<p>NVDA: 101.49%</p>}>
        <button type="button" onClick={() => (clicks += 1)}>
          ROE
        </button>
      </Term>
    </TermNotes>,
  );
  await user.hover(screen.getByRole("button", { name: "ROE" }));
  const shown = await screen.findByRole("tooltip");
  expect(shown.textContent).toContain("净资产收益率");
  expect(shown.textContent).toContain("NVDA: 101.49%");

  await user.click(screen.getByRole("button", { name: "ROE" }));
  expect(clicks).toBe(1);
});
