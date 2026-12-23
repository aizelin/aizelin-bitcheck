# Contributing to aizelin-bitcheck

Bug reports, test cases and patches are welcome, in English or French.

## Before you start

- For anything larger than a small fix, open an [issue](https://github.com/aizelin/aizelin-bitcheck/issues/new/choose) first.
- Report security problems privately, as described in [SECURITY.md](SECURITY.md).
- No third-party Python dependency: the standard library only.

## Making a change

1. Fork the repository and create a branch from `main`.
2. Add a test for any change of behaviour, then run the suite:

   ```sh
   tests/run.sh
   ```

3. Update `README.md` and `README.fr.md` together when what the tool does or does not check changes.
   The "Limits" section is part of the contract.
4. Keep commits focused, with a short subject line, and open a pull request.

By contributing, you agree that your contributions are licensed under the [Apache License 2.0](LICENSE).
