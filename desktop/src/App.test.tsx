import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";

const emptyApi = (): DesktopApi => ({
  chooseLibrary: vi.fn().mockResolvedValue(null),
  inspectSoundSeekerIndex: vi.fn().mockResolvedValue({
    detected: false,
    indexRoot: null,
    libraryCount: 0,
    discoveredCount: 0,
    browsableCount: 0,
    searchableCount: 0,
    readyForImport: false,
    libraries: [],
  }),
  listLibraries: vi.fn().mockResolvedValue([]),
  scanLibrary: vi.fn(),
  searchAudio: vi.fn().mockResolvedValue([]),
  toAssetUrl: (path) => `asset://${path}`,
});

describe("SFX Desk standalone shell", () => {
  it("keeps compact resource navigation, resize controls and the full-width player in the workbench", () => {
    localStorage.clear();
    render(<App api={emptyApi()} />);
    expect(screen.getByRole("banner", { name: "应用工具栏" })).toBeVisible();
    expect(screen.getByRole("tab", { name: "路径" })).toBeVisible();
    const splitter = screen.getByRole("separator", { name: "资源栏宽度" });
    expect(splitter).toHaveAttribute("aria-valuenow", "210");
    fireEvent.keyDown(splitter, { key: "ArrowRight" });
    expect(splitter).toHaveAttribute("aria-valuenow", "220");
    fireEvent.click(screen.getByRole("button", { name: "隐藏详情" }));
    expect(screen.queryByRole("complementary", { name: "音效详情" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "试听播放器" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "显示详情" }));
    expect(screen.getByRole("complementary", { name: "音效详情" })).toBeVisible();
    localStorage.clear();
  });
  it("exposes the complete independent search workspace", () => {
    render(<App api={emptyApi()} />);

    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toBeVisible();
    expect(screen.getByRole("button", { name: "添加素材库" })).toBeVisible();
    expect(screen.getByText("0 个库 · 0 个素材")).toBeVisible();
    expect(screen.getByRole("region", { name: "搜索结果" })).toBeVisible();
    expect(screen.getByRole("complementary", { name: "音效详情" })).toBeVisible();
    expect(screen.getByRole("region", { name: "试听播放器" })).toBeVisible();
    expect(screen.queryByText(/REAPER/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/CLAP 与 UCS 分析将在后台继续/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "素材库" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "索引任务" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "筛选" })).not.toBeInTheDocument();
  });

  it("inspects SoundSeeker only on explicit import navigation and waits until CLAP vectors finish", async () => {
    const user = userEvent.setup();
    const inspectSoundSeekerIndex = vi.fn().mockResolvedValue({
      detected: true,
      indexRoot: "D:\\seekersuoyin",
      libraryCount: 1,
      discoveredCount: 157738,
      browsableCount: 157738,
      searchableCount: 0,
      readyForImport: false,
      libraries: [
        {
          libraryId: "79af96f49f1c07e2",
          displayName: "Boom Library",
          sourcePath: "\\\\audioshare\\Audio\\Boom Library",
          discoveredCount: 157738,
          browsableCount: 157738,
          searchableCount: 0,
          failures: 0,
          embeddingSpaceId: "clap-lora-v3",
          encoderVersion: "clap-audio-v2-b1fix",
          vectorsComplete: false,
          vectorArtifactsValid: false,
          importState: "waiting_for_vectors",
          statusMessage: "元数据已发现，等待 SoundSeeker 完成 CLAP 向量索引。",
        },
      ],
    });
    const api: DesktopApi = { ...emptyApi(), inspectSoundSeekerIndex };

    render(<App api={api} />);

    await user.click(screen.getByRole("button", { name: "库与索引" }));
    expect(inspectSoundSeekerIndex).not.toHaveBeenCalled();
    expect(screen.queryByRole("region", { name: "SoundSeeker 索引迁移状态" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "导入 SoundSeeker 索引" }));
    expect(await screen.findByText("检测到 SoundSeeker 索引")).toBeVisible();
    expect(screen.getByText("Boom Library · 157,738 个素材")).toBeVisible();
    expect(screen.getByText("CLAP 向量尚未完成")).toBeVisible();
    expect(screen.queryByRole("button", { name: "导入 Boom Library" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "刷新 SoundSeeker 状态" }));
    await waitFor(() => expect(inspectSoundSeekerIndex).toHaveBeenCalledTimes(2));
  });

  it("shows readiness for every detected SoundSeeker library", async () => {
    const status = {
      detected: true,
      indexRoot: "D:\\seekersuoyin",
      libraryCount: 2,
      discoveredCount: 12,
      browsableCount: 12,
      searchableCount: 4,
      readyForImport: true,
      libraries: [
        {
          libraryId: "ready-library",
          displayName: "Ready Library",
          sourcePath: "E:\\Ready Library",
          discoveredCount: 4,
          browsableCount: 4,
          searchableCount: 4,
          failures: 0,
          embeddingSpaceId: "clap-lora-v3",
          encoderVersion: "clap-audio-v2-b1fix",
          vectorsComplete: true,
          vectorArtifactsValid: true,
          importState: "ready" as const,
          statusMessage: "CLAP 向量与 ID 已完成基础校验，可进入只读导入。",
        },
        {
          libraryId: "waiting-library",
          displayName: "Waiting Library",
          sourcePath: "E:\\Waiting Library",
          discoveredCount: 8,
          browsableCount: 8,
          searchableCount: 0,
          failures: 0,
          embeddingSpaceId: "clap-lora-v3",
          encoderVersion: "clap-audio-v2-b1fix",
          vectorsComplete: false,
          vectorArtifactsValid: false,
          importState: "waiting_for_vectors" as const,
          statusMessage: "元数据已发现，等待 SoundSeeker 完成 CLAP 向量索引。",
        },
      ],
    };
    const api: DesktopApi = {
      ...emptyApi(),
      inspectSoundSeekerIndex: vi.fn().mockResolvedValue(status),
    };

    render(<App api={api} />);

    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    expect(api.inspectSoundSeekerIndex).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "导入 SoundSeeker 索引" }));
    expect(await screen.findByText("Ready Library · 4 个素材")).toBeVisible();
    expect(screen.getByText("Waiting Library · 8 个素材")).toBeVisible();
    expect(screen.getByText("CLAP 向量已通过基础校验")).toBeVisible();
    expect(screen.getByText("CLAP 向量尚未完成")).toBeVisible();
    expect(screen.queryByRole("button", { name: "导入 Waiting Library" })).not.toBeInTheDocument();
  });

  it("scans a chosen library and exposes searchable playable results", async () => {
    const user = userEvent.setup();
    const api: DesktopApi = {
      chooseLibrary: vi.fn().mockResolvedValue("E:\\Personal SFX"),
      inspectSoundSeekerIndex: vi.fn().mockResolvedValue({
        detected: false,
        indexRoot: null,
        libraryCount: 0,
        discoveredCount: 0,
        browsableCount: 0,
        searchableCount: 0,
        readyForImport: false,
        libraries: [],
      }),
      listLibraries: vi.fn().mockResolvedValue([]),
      scanLibrary: vi.fn().mockResolvedValue({
        libraryId: "library-1",
        libraryName: "Personal SFX",
        rootPath: "E:\\Personal SFX",
        discoveredFiles: 2,
        indexedFiles: 2,
        failedFiles: 0,
      }),
      searchAudio: vi.fn().mockResolvedValue([
        {
          id: 42,
          libraryId: "library-1",
          path: "E:\\Personal SFX\\Doors\\Heavy Metal Door Slam.wav",
          fileName: "Heavy Metal Door Slam.wav",
          extension: "wav",
          parentPath: "E:\\Personal SFX\\Doors",
          sizeBytes: 8192,
          score: 0.93,
        },
      ]),
      toAssetUrl: (path) => `asset://${path}`,
    };

    render(<App api={api} />);
    await user.click(screen.getByRole("button", { name: "添加素材库" }));

    await waitFor(() => expect(api.scanLibrary).toHaveBeenCalledWith("E:\\Personal SFX"));
    expect(await screen.findByText("Heavy Metal Door Slam.wav")).toBeVisible();
    expect(screen.getByText("1 个库 · 2 个素材")).toBeVisible();

    await user.clear(screen.getByRole("searchbox", { name: "搜索音效" }));
    await user.type(screen.getByRole("searchbox", { name: "搜索音效" }), "metal door{enter}");
    await waitFor(() => expect(api.searchAudio).toHaveBeenLastCalledWith("metal door", 200));

    await user.click(screen.getByRole("button", { name: "选择 Heavy Metal Door Slam.wav" }));
    expect(screen.getByRole("complementary", { name: "音效详情" })).toHaveTextContent(
      "E:\\Personal SFX\\Doors",
    );
    expect(screen.getByLabelText("音频预览")).toHaveAttribute(
      "src",
      "asset://E:\\Personal SFX\\Doors\\Heavy Metal Door Slam.wav",
    );
  });
});
