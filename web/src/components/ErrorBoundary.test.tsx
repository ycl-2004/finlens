import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { ErrorBoundary } from "./ErrorBoundary";

test("a page that fails to draw leaves a message in its place, and can be tried again", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  let broken = true;
  const Page = () => {
    if (broken) throw new Error("no such row");
    return <p>The page</p>;
  };
  render(
    <ErrorBoundary>
      <Page />
    </ErrorBoundary>,
  );
  expect(screen.getByRole("alert").textContent).toContain("no such row");

  broken = false;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(screen.getByText("The page")).toBeTruthy();
});
