import { within } from "@testing-library/react";

export function revealHistoryActions(group: HTMLElement): HTMLElement {
  const control = within(group).getAllByRole("button").find((button) => !(button as HTMLButtonElement).disabled);
  if (!control) throw new Error("History actions have no enabled keyboard target");
  control.focus();
  return control;
}
