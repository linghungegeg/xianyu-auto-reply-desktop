# 3.0.2 migration distribution checkpoint

Date: 2026-10-10 (Asia/Shanghai)
Branch: codex/embedded-webview-v2

## Included fixes

Reviewed account/browser migration fixes, Cookie renewal and synchronization,
order response/identifier precision, IM reuse, product titles on first message,
platform read acknowledgments, overview refresh, and client update integrity.
Historical redelivery eligibility and existing order records are not changed.

## Verified release gates

- Existing green-package build with RETAIN_USER_DATA=0.
- 385 tests pass; local TypeScript/Vite build succeeds.
- 68 SQLite tables: 65 business tables empty. Only system defaults,
  scheduled-task definitions and publish-address templates are seeded.
- No license, login profiles, service .env, runtime logs, backup or hotfix state.
- 18 captcha samples keep only passed/slide_code/trail in the packaged copy;
  recorded Cookie/session metadata is excluded, source samples remain unchanged.
- 603 source/frontend files match the release; 488 backend/Electron code files
  are semantically identical to the self-use package.
- Frontend is rebuilt/obfuscated from the same reviewed source, not byte-identical.
- Actual isolated Electron executable starts all three backend services and frontend.
  Health responses report 3.0.2, connected DB, and HTTP 200; frontend ready at 27.32s;
  local version/update-status endpoints respond; smoke exits 0.
- Main-window waiting budget covers serial service startup rather than failing at 45s.
  Same fix applied to self-use without changing its user database.

## Delivery boundary

Full green distribution ZIP, not hotfix. Self-use data kept separate.
ZIP CRC, critical file hashes and SHA256 recorded alongside release verification.
No push, merge, server deployment or remote publication in this checkpoint.
Empty-account startup tests do not replace live marketplace delivery acceptance.
