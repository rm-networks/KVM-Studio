# Releases

## Numbers

`1.3.2`: the last number goes up for fixes and small functions, the middle one for a larger
step. Every version updates from any older one: settings, virtual machines and networks are
kept.

Only the latest version receives fixes, security ones included: see
[SECURITY.md](../SECURITY.md).

## Notes

[CHANGELOG.md](../CHANGELOG.md) is written with the changes themselves. The section of a
version is what the [releases page](https://github.com/rm-networks/KVM-Studio/releases)
shows: the CI takes it from there, and does not publish a version without its section. It
has up to four parts, in this order:

| Part | Content |
| --- | --- |
| Security | Problems that someone could use against you. The application reads this title: see [SECURITY.md](../SECURITY.md#how-a-security-problem-is-fixed) |
| New | What did not exist |
| Better | What changed |
| Fixed | What did not work |

What each version was tried on is in [TESTS.md](TESTS.md), what it does not do in
[LIMITATIONS.md](LIMITATIONS.md).

## Checking a file

`SHA256SUMS` is next to the packages:

```bash
sha256sum --check --ignore-missing SHA256SUMS
```

The attestation says that the CI of this repository built the file, and from which commit:

```bash
gh attestation verify kvm-studio-1.3.2-x64-setup.exe --repo rm-networks/KVM-Studio
```

The APT, DNF and pacman repositories are signed. Their key is in
[INSTALL.md](INSTALL.md#package-repositories).

## Making a release

1. Put the version in `backend/pyproject.toml` and the other places a test compares, and its
   section, with its date, in CHANGELOG.md.
2. Try the update from the former version on real systems, and write TESTS.md.
3. Once the CI is green on `main`, push the tag:

   ```bash
   git tag -a v1.3.2 -m "KVM Studio 1.3.2"
   git push origin v1.3.2
   ```

The CI then builds the packages, installs, updates and removes them on each system, signs
the repositories, writes `SHA256SUMS` and the attestations, and publishes. A published tag
is never moved: a mistake gets a new number.
