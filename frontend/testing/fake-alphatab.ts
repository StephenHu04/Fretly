// Stands in for alphaTab in Vitest (jsdom can't draw): records what it was
// asked to draw, and finishes or fails as a test says.
import { vi } from "vitest";

type Listener = (arg?: unknown) => void;

export const drawn: { tex: string; element: HTMLElement; api: AlphaTabApi }[] = [];
/** A drawn note: where alphaTab would say its fret number is. */
export type FakeNote = { string: number; beat?: FakeBeat; box: { x: number; y: number; w: number; h: number } };
type FakeBeat = { notes: FakeNote[] };
export type FakeScore = { tracks: { staves: { bars: { voices: { beats: FakeBeat[] }[] }[] }[] }[] };

/** How the next drawings go: failing, or with this score laid out. */
export const behaviour: { fail: boolean; score: FakeScore | null } = { fail: false, score: null };

/** A score of one voice: ``bars`` of beats, each a list of [alphaTab string, x] for its notes. */
export function fakeScore(bars: [number, number][][][]): FakeScore {
  const beats = (bar: [number, number][][]) =>
    bar.map((notes) => {
      const beat: FakeBeat = { notes: [] };
      beat.notes = notes.map(([string, x]) => ({ string, beat, box: { x, y: 10 * string, w: 8, h: 10 } }));
      return beat;
    });
  return { tracks: [{ staves: [{ bars: bars.map((bar) => ({ voices: [{ beats: beats(bar) }] })) }] }] };
}

class Emitter {
  private listeners: Listener[] = [];
  on(listener: Listener) {
    this.listeners.push(listener);
  }
  emit(arg?: unknown) {
    this.listeners.forEach((l) => l(arg));
  }
}

export class AlphaTabApi {
  renderFinished = new Emitter();
  error = new Emitter();
  noteMouseDown = new Emitter();
  scoreLoaded = new Emitter();
  score: FakeScore | null = null;
  /** The stylesheet the score was loaded with, after the listeners changed it. */
  stylesheet = { tabConfig: {} as Record<string, unknown> };
  boundsLookup = {
    findBeat: (beat: FakeBeat) => ({ notes: beat.notes.map((note) => ({ note, noteHeadBounds: note.box })) }),
  };
  destroy = vi.fn();
  print = vi.fn();
  constructor(readonly element: HTMLElement, readonly options: unknown) {}
  tex(tex: string) {
    drawn.push({ tex, element: this.element, api: this });
    this.score = behaviour.score;
    this.scoreLoaded.emit({ stylesheet: this.stylesheet });
    queueMicrotask(() => (behaviour.fail ? this.error.emit(new Error("bad tex")) : this.renderFinished.emit()));
  }
}

/** A click on the note at ``bar``/``beat`` on alphaTab's ``string`` (6 = high e), in the latest drawing. */
export function clickNote(bar: number, beat: number, string: number) {
  drawn.at(-1)!.api.noteMouseDown.emit({ string, beat: { index: beat, voice: { bar: { index: bar } } } });
}
