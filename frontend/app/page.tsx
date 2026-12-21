import { ServerStatus } from "./server-status";
import styles from "./page.module.css";

export default function Home() {
  return (
    <main className={styles.main}>
      <h1>Fretly</h1>
      <p>Guitar recordings to tablature.</p>
      <ServerStatus />
    </main>
  );
}
