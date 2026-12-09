# Rust для проекта STM32CubeMX с CMake

Шаблон добавляется в корень проекта, сгенерированного STM32CubeMX. Скрипты в `tools` переносят точку входа, инициализацию периферии и обработчики прерываний из C в Rust. Cargo собирает библиотеку из `rust/Cargo.toml`, а CMake связывает её со startup-файлом, HAL и middleware CubeMX. Bindgen получает заголовки, макросы и параметры ARM из сборки CMake.

## Инициализация

1. В STM32CubeMX выберите **Project Manager → Toolchain / IDE → CMake** и **Default Compiler/Linker → GCC**. Нажмите **Generate Code**.
2. Откройте каталог с одним файлом `.ioc` и сгенерированным `CMakeLists.txt`. Убедитесь, что `python` доступен в PATH. Выполните в PowerShell следующее, заменив путь к шаблону и имя Rust-пакета.

   ```powershell
   cargo install cargo-generate --locked
   cargo generate --path "D:/Workspace/ADC_Recorder_Firmware_CPP/template" --init --name my-firmware --no-workspace --allow-commands
   ```

   Для STM32H743 примите значения `thumbv7em-none-eabihf` и `cortex-m7`. Для другой серии задайте Rust target и CPU, соответствующие флагам `-mcpu` и `-mfloat-abi` в сгенерированном `cmake/gcc-arm-none-eabi.cmake`. Например, для Cortex-M3 используйте `thumbv7m-none-eabi` и `cortex-m3`.

3. `cargo generate` добавляет `tools/cubemx.py`, `tools/cubemx_before.py`, `tools/cubemx_after.py` и `tools/cubemx_main.py`. Флаг `--allow-commands` разрешает шаблону запустить Python для записи обеих строк в `.ioc`. Переоткройте этот файл в CubeMX после генерации шаблона.

   ```ini
   ProjectManager.UAScriptBeforePath=tools/cubemx_before.py
   ProjectManager.UAScriptAfterPath=tools/cubemx_after.py
   ```

## Сборка

Понадобятся Rust stable с `rustfmt`, Python 3.8+ с `pycparser`, CMake 3.23+, Ninja, Arm GNU Toolchain (например, из STM32CubeCLT) и libclang для bindgen. Добавьте инструменты в PATH и при необходимости задайте `LIBCLANG_PATH` каталогом с `libclang.dll`.

```powershell
python -m pip install pycparser
rustup component add rustfmt
rustup target add thumbv7em-none-eabihf
cmake --preset RustDebug
cmake --build --preset RustDebug
cmake --preset RustRelease
cmake --build --preset RustRelease
```

Для другого микроконтроллера установите выбранный при генерации Rust target. ELF и MAP лежат в `build/RustDebug` и `build/RustRelease`. Чтобы открыть для Rust API дополнительного компонента CubeMX, добавьте его публичный заголовок в `rust/wrapper.h`.

## Повторная генерация

Перед **Generate Code** CubeMX запускает `tools/cubemx_before.py` для проверки секций `USER CODE`. После генерации `tools/cubemx_after.py` обновляет Rust-файлы. CMake запускает этот же экспорт перед Cargo, чтобы Rust-файлы соответствовали текущим C-исходникам. Для отдельного экспорта выполните `python tools/cubemx.py` из корня проекта.

Начальную настройку платы скрипт записывает в `rust/src/board.rs`, обработчики в `rust/src/interrupts.rs`, адаптеры C-макросов в `rust/cubemx_generated.h`. Размещайте прикладной код в секциях `USER CODE` файла `rust/src/board.rs` или в отдельных Rust-модулях. Скрипт сохраняет заполненные Rust-секции и останавливается, если в новой конфигурации секция пропала или для неё одновременно задан код в C.

Конвертер поддерживает конструкции CubeMX, используемые в STM32H743 ADC Recorder, включая штатную инициализацию HAL и простые IRQ-обработчики. Если CubeMX выдаст незнакомую конструкцию, скрипт завершится с указанием причины. Для проекта с раздельными файлами инициализации включите их заголовки через `main.c` или `rust/wrapper.h`.
