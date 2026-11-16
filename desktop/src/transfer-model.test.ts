import { describe, expect, it } from "vitest";
import { acceptedTransferAction, transferOutcomeMessage } from "./transfer-model";

describe("native transfer outcome contract", () => {
  it.each([
    [{ status: "cancelled", effect: 1 }, "拖放已取消"],
    [{ status: "not_started", effect: 0 }, "拖放未启动"],
    [{ status: "dropped", effect: 0 }, "未被目标接收"],
    [{ status: "dropped", effect: 1 }, "目标已接受文件复制"],
    [{ status: "dropped", effect: 2 }, "未确认接受文件复制"],
    [{ status: "copied", effect: 1 }, "已复制"],
    [undefined, "无法确认传输结果"],
  ] as const)("reports %j without claiming DAW import", (result, expected) => {
    expect(transferOutcomeMessage(result)).toContain(expected);
    expect(transferOutcomeMessage(result)).not.toMatch(/已导入|已发送/);
    if (result?.status !== "copied") expect(transferOutcomeMessage(result)).not.toContain("已复制");
  });

  it.each([
    [{ status: "copied", effect: 1 }, true, "copy"],
    [{ status: "copied", effect: 0 }, true, "copy"],
    [{ status: "copied", effect: 1 }, false, null],
    [{ status: "dropped", effect: 1 }, false, "drag"],
    [{ status: "dropped", effect: 1 }, true, null],
    [{ status: "dropped", effect: 0 }, false, null],
    [{ status: "dropped", effect: 2 }, false, null],
    [{ status: "dropped", effect: 3 }, false, null],
    [{ status: "dropped", effect: NaN }, false, null],
    [{ status: "cancelled", effect: 1 }, false, null],
    [{ status: "cancelled", effect: 1 }, true, null],
    [{ status: "not_started", effect: 1 }, false, null],
    [undefined, false, null],
    [undefined, true, null],
  ] as const)("records %j with clipboard=%s as %s", (result, clipboard, action) => {
    expect(acceptedTransferAction(result, clipboard)).toBe(action);
  });
});
