// Stands in for alphaTab in Vitest (jsdom can't draw): records what it was
// asked to draw, and finishes or fails as a test says.
import { vi } from "vitest";

type Listener = (arg?: unknown) => void;

export const drawn: { tex: string; element: HTMLElement; api: AlphaTabApi }[] = [];
export const behaviour = { fail: false };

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
  destroy = vi.fn();
  print = vi.fn();
  constructor(readonly element: HTMLElement, readonly options: unknown) {}
  tex(tex: string) {
    drawn.push({ tex, element: this.element, api: this });
    queueMicrotask(() => (behaviour.fail ? this.error.emit(new Error("bad tex")) : this.renderFinished.emit()));
  }
}

/** A click on the note at ``bar``/``beat`` on alphaTab's ``string`` (6 = high e), in the latest drawing. */
export function clickNote(bar: number, beat: number, string: number) {
  drawn.at(-1)!.api.noteMouseDown.emit({ string, beat: { index: beat, voice: { bar: { index: bar } } } });
}
