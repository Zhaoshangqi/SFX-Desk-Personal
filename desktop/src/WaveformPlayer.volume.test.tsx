import { createRef, useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import WaveformPlayer from "./WaveformPlayer";
import type { DesktopApi } from "./lib/backend";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it.each([.37, 0])("keeps the shared volume %s through a keyed material change and before autoplay", async (initial) => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  const playedVolumes: number[] = [];
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
    playedVolumes.push(this.volume); return Promise.resolve();
  });
  const audioRef = createRef<HTMLAudioElement>();
  const api = { toAssetUrl: (path: string) => path } as DesktopApi;
  function Host() {
    const [volume, setVolume] = useState(1);
    const [identifier, setIdentifier] = useState(1);
    return <><button onClick={() => setIdentifier(2)}>切换测试素材</button><WaveformPlayer key={identifier}
      file={{ id: identifier, libraryId: "fixture", fileName: `${identifier}.wav`, path: `E:/${identifier}.wav`, extension: "wav", parentPath: "E:/", sizeBytes: 10, score: null }}
      preview={{ fileId: identifier, path: `E:/proxy-${identifier}.wav`, duration: 1, peaks: [.5] }}
      audioRef={audioRef} api={api} onPlayed={() => {}} volume={volume} onVolumeChange={setVolume} /></>;
  }
  render(<Host />);
  fireEvent.change(screen.getByLabelText("音量"), { target: { value: String(initial) } });
  fireEvent.click(screen.getByText("切换测试素材"));
  expect(screen.getByLabelText("音量")).toHaveValue(String(initial));
  expect(audioRef.current!.volume).toBe(initial);
  expect((screen.getByLabelText("选区音频预览") as HTMLAudioElement).volume).toBe(initial);
  fireEvent.click(screen.getByRole("button", { name: /^播放$/ }));
  expect(playedVolumes).toEqual([initial]);
});
