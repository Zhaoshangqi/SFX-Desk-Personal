import type { NativeTransferResult } from "./lib/backend";

export function transferOutcomeMessage(result: NativeTransferResult | void): string {
  if (result?.status === "cancelled") return "拖放已取消，没有确认交付";
  if (result?.status === "not_started") return "拖放未启动；请重新按住并拖动";
  if (result?.status === "dropped" && result.effect === 0) return "拖放结束，但未被目标接收";
  if (result?.status === "dropped" && result.effect === 1) return "目标已接受文件复制；请在目标 DAW 核对导入与保存结果";
  if (result?.status === "dropped") return "拖放结果未确认接受文件复制；请在目标软件核对";
  if (result?.status === "copied") return "已复制文件，可在支持文件粘贴的软件中粘贴";
  return "无法确认传输结果；请在目标软件核对";
}

export function acceptedTransferAction(result: NativeTransferResult | void, clipboard: boolean): "drag" | "copy" | null {
  if (clipboard && result?.status === "copied") return "copy";
  if (!clipboard && result?.status === "dropped" && result.effect === 1) return "drag";
  return null;
}
