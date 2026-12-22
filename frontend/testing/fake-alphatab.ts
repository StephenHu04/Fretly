// Stands in for alphaTab in Vitest (jsdom can't draw): records what it was
// asked to draw, and finishes or fails as a test says.
import { vi } from "vitest";

type Listener = (arg?: unknown) => void;

export const drawn: { tex: string; element: HTMLElement }[] = [];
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
  destroy = vi.fn();
  constructor(readonly element: HTMLElement, readonly options: unknown) {}
  tex(tex: string) {
    drawn.push({ tex, element: this.element });
    queueMicrotask(() => (behaviour.fail ? this.error.emit(new Error("bad tex")) : this.renderFinished.emit()));
  }
}
