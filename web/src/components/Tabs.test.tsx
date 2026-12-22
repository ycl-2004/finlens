import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, test } from "vitest";

import { TabPanel, Tabs } from "./Tabs";

const TABS = [
  ["one", "One"],
  ["two", "Two"],
  ["three", "Three"],
] as const;

function Page() {
  const [active, setActive] = useState<(typeof TABS)[number][0]>("one");
  return (
    <>
      <Tabs name="t" label="Parts" tabs={TABS} active={active} onPick={setActive} />
      <TabPanel name="t" active={active}>
        Content of {active}
      </TabPanel>
    </>
  );
}

test("the arrow keys move between tabs, which are one stop for the Tab key", async () => {
  const user = userEvent.setup();
  render(<Page />);
  await user.tab();
  expect(document.activeElement).toBe(screen.getByRole("tab", { name: "One" }));

  await user.keyboard("{ArrowRight}");
  expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Two" }));
  expect(screen.getByRole("tabpanel", { name: "Two" }).textContent).toBe("Content of two");

  await user.keyboard("{End}{ArrowRight}");
  expect(screen.getByRole("tab", { name: "One" }).getAttribute("aria-selected")).toBe("true");
  await user.keyboard("{ArrowLeft}");
  expect(screen.getByRole("tabpanel", { name: "Three" })).toBeTruthy();
});

test("the browser's own shortcuts pass through", async () => {
  const user = userEvent.setup();
  render(<Page />);
  await user.tab();
  await user.keyboard("{Alt>}{ArrowLeft}{/Alt}{Meta>}{ArrowLeft}{/Meta}");
  expect(screen.getByRole("tabpanel", { name: "One" })).toBeTruthy();
});
