"""Build a small git repo with one `git fast-import` call. Much faster than one process per commit on Windows."""
import subprocess

DAY = 86_400
T0 = 1_600_000_000


class FastRepo:
    def __init__(self, path):
        self.path, self.out, self.n, self.tip, self.t = path, [], 0, {}, T0

    def add(self, msg, files, author="Ann <ann@x.org>", branch="main", base=None, merge=None, days=1):
        """files: {path: text, or None to delete}. base/merge: marks. Returns the new mark."""
        self.n += 1
        self.t += days * DAY
        data = msg.encode()
        self.out += [f"commit refs/heads/{branch}\nmark :{self.n}\n".encode(),
                     f"author {author} {self.t} +0000\ncommitter {author} {self.t} +0000\n".encode(),
                     b"data %d\n%s\n" % (len(data), data)]
        parent = base or self.tip.get(branch)
        if parent:
            self.out.append(f"from :{parent}\n".encode())
        if merge:
            self.out.append(f"merge :{merge}\n".encode())
        for path, text in files.items():
            if text is None:
                self.out.append(f"D {path}\n".encode())
            else:
                b = text.encode()
                self.out.append(b"M 100644 inline %s\ndata %d\n%s\n" % (path.encode(), len(b), b))
        self.tip[branch] = self.n
        return self.n

    def build(self):
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.path)], check=True)
        subprocess.run(["git", "-C", str(self.path), "fast-import", "--quiet", "--export-marks=marks"],
                       input=b"".join(self.out), check=True)
        self.sha = {int(m[1:]): s for m, s in
                    (x.split() for x in (self.path / "marks").read_text().splitlines())}
        return self


def lines(n, tag="x"):
    return "".join(f"{tag}{i} = {i}\n" for i in range(n))
