import ChangeList from "@/components/ChangeList";
import { changes } from "@/lib";

export default function Page() {
  return (
    <>
      <h1>Scored changes</h1>
      <p>
        The latest {changes.latest} landed changes of each development repo, replayed as pull requests. Each repo&apos;s
        model was fitted only on what was known before the first change listed.
      </p>
      <p className="sub">
        The score is the share of the repo&apos;s recent changes that rank lower. It is a review order, not a statement
        that a change has a bug.
      </p>
      <ChangeList />
    </>
  );
}
