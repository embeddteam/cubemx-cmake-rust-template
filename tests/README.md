# Проекты для проверки шаблона

Образцы сгенерированы STM32CubeMX 6.19.0 с настройками **CMake** и **GCC**. Каждый каталог содержит `.ioc`, C-исходники и библиотеки, необходимые для сборки. Скрипты до и после генерации CubeMX регистрирует шаблон при установке.

| Каталог | Микроконтроллер | `rust_target` | `rust_cpu` |
|---|---|---|---|
| `TestConverter` | STM32F103CBT6 | `thumbv7m-none-eabi` | `cortex-m3` |
| `ADC_Recorder_Firmware_CPP` | STM32H743ZIT6 | `thumbv7em-none-eabihf` | `cortex-m7` |

ADC Recorder сгенерирован из исходного `.ioc` в пустом каталоге. В нём есть штатный код CubeMX для периферии и FreeRTOS. `TestConverter` сгенерирован с копированием необходимых библиотек. Для проверки работайте с копией, поскольку шаблон преобразует исходники в выбранном каталоге.

Из корня репозитория шаблона выполните в PowerShell:

```powershell
$template = (Get-Location).Path
$testDir = Join-Path ([System.IO.Path]::GetTempPath()) ([System.IO.Path]::GetRandomFileName())
New-Item -ItemType Directory -Path $testDir | Out-Null
Copy-Item -LiteralPath 'tests/TestConverter','tests/ADC_Recorder_Firmware_CPP' -Destination $testDir -Recurse

Push-Location (Join-Path $testDir 'TestConverter')
cargo generate --path $template --init --name test-converter --no-workspace --allow-commands --silent --define rust_target=thumbv7m-none-eabi --define rust_cpu=cortex-m3
cargo build
Pop-Location

Push-Location (Join-Path $testDir 'ADC_Recorder_Firmware_CPP')
cargo generate --path $template --init --name adc-recorder --no-workspace --allow-commands --silent --define rust_target=thumbv7em-none-eabihf --define rust_cpu=cortex-m7
cargo build
Pop-Location
```

После преобразования точка входа и обработчики появляются в `Core/main.rs` и `Core/interrupts.rs`, а поддержка платы переносится в `Platform`. `cargo build` создаёт ELF и MAP в `target/<rust_target>/debug`.
