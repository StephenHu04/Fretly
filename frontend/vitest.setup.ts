// Testing Library clears the page after each test only when Vitest's globals
// are on. They're off here, so clear it explicitly.
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(cleanup);
