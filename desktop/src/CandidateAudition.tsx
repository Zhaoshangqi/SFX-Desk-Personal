import type { KeyboardEvent } from "react";
import type { AudioFileRecord } from "./contracts";
import "./styles/candidate-audition.css";

const slots = ["A", "B", "C"] as const;

export interface CandidateAuditionProps<Candidate extends AudioFileRecord = AudioFileRecord> {
  candidates: readonly Candidate[];
  candidateToAdd: Candidate | null;
  selectedCandidateId: number | null;
  levelMatch: boolean;
  onCandidatesChange: (candidates: Candidate[]) => void;
  onAudition: (candidate: Candidate) => void;
  onLevelMatchChange: (enabled: boolean) => void;
}

export default function CandidateAudition<Candidate extends AudioFileRecord>({ candidates, candidateToAdd, selectedCandidateId,
  levelMatch, onCandidatesChange, onAudition, onLevelMatchChange }: CandidateAuditionProps<Candidate>) {
  const pinned = [...new Map(candidates.map((candidate) => [candidate.id, candidate])).values()].slice(0, slots.length);
  const auditionable = pinned.filter((candidate) => candidate.available !== false);
  const playable = auditionable.length >= 2;
  const addBlock = pinned.length >= slots.length ? "最多对比三条素材"
    : !candidateToAdd ? "未选中素材" : candidateToAdd.available === false ? "素材不可用"
      : pinned.some((candidate) => candidate.id === candidateToAdd.id) ? "已加入对比" : "";

  const audition = (candidate: Candidate) => {
    if (playable && candidate.available !== false && selectedCandidateId !== candidate.id) onAudition(candidate);
  };

  const keyDown = (event: KeyboardEvent<HTMLUListElement>) => {
    if (!playable || event.defaultPrevented || event.nativeEvent.isComposing || event.keyCode === 229
      || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey
      || !(event.target instanceof Element) || !event.target.closest("[data-audition-slot]")) return;
    const arrow = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    const slot = slots.findIndex((letter) => letter === event.key.toUpperCase());
    if (!arrow && slot < 0) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.repeat) return;
    const selected = auditionable.findIndex((candidate) => candidate.id === selectedCandidateId);
    const size = auditionable.length;
    const next = arrow ? auditionable[selected < 0 ? (arrow > 0 ? 0 : size - 1) : (selected + arrow + size) % size] : pinned[slot];
    if (!next || next.available === false) return;
    event.currentTarget.querySelector<HTMLButtonElement>(`[data-audition-slot="${pinned.indexOf(next)}"]`)?.focus();
    audition(next);
  };

  return <section className="candidate-audition" aria-label="A/B 对比试听" data-audition-controls>
    <div className="candidate-audition__toolbar">
      <strong>A/B 对比</strong>
      <button type="button" disabled={Boolean(addBlock)} title={addBlock || candidateToAdd?.fileName} onClick={() => {
        if (!addBlock && candidateToAdd) onCandidatesChange([...pinned, candidateToAdd]);
      }}>加入对比</button>
      <label title="按波形峰值估算电平，仅影响全段试听"><input type="checkbox" checked={levelMatch}
        onChange={(event) => onLevelMatchChange(event.target.checked)} />电平匹配</label>
    </div>
    {pinned.length > 0 ? <ul className="candidate-audition__slots" aria-label="对比素材" onKeyDown={keyDown}>
      {pinned.map((candidate, index) => {
        const slot = slots[index];
        const label = `${slot}：${candidate.fileName}`;
        const unavailable = candidate.available === false;
        return <li key={candidate.id} className="candidate-audition__slot">
          <button type="button" className="candidate-audition__play" data-audition-slot={index}
            disabled={!playable || unavailable} aria-label={`试听 ${label}`} aria-keyshortcuts={`${slot} ArrowLeft ArrowRight`}
            aria-pressed={!unavailable && selectedCandidateId === candidate.id}
            title={unavailable ? `${candidate.fileName}（不可用）` : !playable ? "至少需要两条可用素材" : candidate.fileName}
            onClick={() => audition(candidate)}><b>{slot}</b><span>{candidate.fileName}</span></button>
          <button type="button" className="candidate-audition__remove" title={`移除 ${label}`} aria-label={`移除 ${label}`}
            onClick={() => onCandidatesChange(pinned.filter((entry) => entry.id !== candidate.id))}>×</button>
        </li>;
      })}
    </ul> : null}
  </section>;
}
