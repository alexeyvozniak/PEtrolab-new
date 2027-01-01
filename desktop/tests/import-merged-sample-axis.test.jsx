// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ImportBlockReview } from "../src/ImportBlockReview";

afterEach(cleanup);

test("editing physical analysis bounds preserves the reported Sample axis", async () => {
  const section = {
    sheet_name: "Data", block_id: "Data:5", enabled: true,
    orientation: "columns_are_analyses", header_row: 5, header_column: 2,
    data_start_row: 6, data_end_row: 12, data_start_column: 3, data_end_column: 8,
    analysis_axis_role: "Sample", analysis_axis_field: "Sample",
    analysis_identity_policy: "source_column", mappings: [],
  };
  const onApply = vi.fn();
  render(<ImportBlockReview recipe={{ sections:[section], global_decisions:{} }}
    activeBlockId={section.block_id} onApply={onApply} busy={false} />);
  fireEvent.change(screen.getByLabelText("Последняя колонка Analysis"), { target: { value: "16" } });
  await waitFor(() => expect(onApply).toHaveBeenCalledTimes(1));
  expect(onApply.mock.calls[0][0][0]).toMatchObject({
    block_id: section.block_id, data_end_column:16,
    analysis_axis_role:"Sample", analysis_axis_field:"Sample",
  });
});
