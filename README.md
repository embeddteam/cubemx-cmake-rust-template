# Rust для STM32CubeMX с CMake

Шаблон добавляет Rust в существующий проект STM32CubeMX. CubeMX по-прежнему задаёт тактирование и конфигурацию периферии. Скрипт шаблона переводит точку входа и инициализацию из `main.c` в `Core/main.rs`, а обработчики прерываний — в `Core/interrupts.rs`. Прошивка собирается командой `cargo build`. Cargo вызывает CMake для сборки startup-кода, HAL и middleware, а bindgen делает их C API доступным из Rust через модуль `ffi`.

## Подготовка

Понадобятся STM32CubeMX, Rust с Cargo и rustup, Python с командой `python`, CMake, Ninja, Arm GNU Toolchain (`arm-none-eabi-gcc`) и libclang. Добавьте исполняемые файлы в `PATH`. Если bindgen не находит libclang, задайте `LIBCLANG_PATH` равным пути к каталогу библиотеки.

В примере используется STM32H743 с ядром Cortex-M7 и параметром `-mfloat-abi=hard`. Установите инструменты и целевую платформу Rust.

```powershell
cargo install cargo-generate --locked
rustup component add rustfmt
rustup target add thumbv7em-none-eabihf
python -m pip install pycparser
```

## Подключение к проекту CubeMX

1. Для примера включите **USART2 → Asynchronous** и установите скорость **115200**. Оставьте инициализацию периферии в `main.c`, чтобы CubeMX разместил там дескриптор `huart2`.
2. В **Project Manager** выберите **Toolchain / IDE → CMake** и **Default Compiler/Linker → GCC**. Нажмите **Generate Code** и закройте проект в CubeMX.
3. Откройте PowerShell в каталоге с файлом `.ioc` и сгенерированным `CMakeLists.txt`. Сохраните исходное состояние проекта в системе контроля версий. Команда ниже заменяет корневой `CMakeLists.txt`, переносит оставшиеся C-файлы и заголовки из `Core/Src` и `Core/Inc` в `Platform` и регистрирует в `.ioc` скрипты для повторной генерации.

```powershell
cargo generate --git https://github.com/embeddteam/cubemx-cmake-rust-template.git --init --name uart-demo --no-workspace --allow-commands --define rust_target=thumbv7em-none-eabihf --define rust_cpu=cortex-m7
```

При инициализации шаблон меняет стандартный `binaryDir` CubeMX в `CMakePresets.json` на `${sourceDir}/target/${presetName}`. Команды `cmake --preset Debug` и `cmake --preset Release` создают файлы сборки в `target/Debug` и `target/Release` соответственно. Пресеты со своим выходным каталогом сохраняют его.

Для другого микроконтроллера сверьте `rust_cpu` и `rust_target` с параметрами `-mcpu` и `-mfloat-abi` в сгенерированном файле `cmake/gcc-arm-none-eabi.cmake`. Установите выбранную цель через `rustup target add`. Например, для Cortex-M3 используются `cortex-m3` и `thumbv7m-none-eabi`. Конвертер поддерживает типовые конструкции инициализации HAL и простые обработчики IRQ. Если в C-коде встретится неподдерживаемая конструкция, экспорт остановится с диагностикой.

Для GitHub достаточно указать `владелец/репозиторий`, опустив `--git`, `https://github.com/` и `.git`. Флаги `-t`, `-n` и `-d` сокращают `--tag`, `--name` и `--define` соответственно. Например, для проекта `test103` на Cortex-M3 с версией шаблона `v0.1.1` команда выглядит так:

```powershell
cargo generate embeddteam/cubemx-cmake-rust-template -t v0.1.1 --init -n test103 --no-workspace --allow-commands -d rust_target=thumbv7m-none-eabi -d rust_cpu=cortex-m3
```

### VS Code и .gitignore

При генерации шаблон отдельно спрашивает, создать ли комплект VS Code и нужен ли `.gitignore`. Оба ответа по умолчанию — «нет». Для установки без этих вопросов добавьте к команде `--define vscode=true --define gitignore=true`. Каждый параметр можно задать отдельно. Если одноимённый файл уже есть в проекте, шаблон сохраняет его содержимое.

Откройте `<имя файла .ioc>.code-workspace` и установите расширения, рекомендованные в `.vscode/extensions.json`. В CMake Tools выберите пресет **Debug**, чтобы C/C++ IntelliSense получил пути заголовков и определения вашего микроконтроллера.

При генерации файлов VS Code можно включить команды Status Bar Parameter. После установки расширения в строке состояния можно выбрать бинарник и профиль. По умолчанию выбран бинарник с именем Cargo-проекта и профиль **Debug**. Профиль **Release** также доступен при инициализации и в строке состояния. **Ctrl+Shift+B** собирает выбранный бинарник, а **F5** запускает ту же задачу и загружает ELF выбранного профиля. Для настройки из командной строки добавьте `--define vscode=true --define vscode_commands=true --define vscode_profile=Release`. Дополнительные бинарники можно добавить в список `firmware` в `.vscode/tasks.json`.

Без команд строки состояния **Ctrl+Shift+B** и **F5** используют задачу `Cargo: build` и профиль **Debug**. Если в проекте уже есть свой `.vscode/tasks.json`, для работы **F5** со сгенерированным `launch.json` в нём нужна задача с именем `Cargo: build`. Для отладки через ST-Link по SWD укажите каталог установки STM32CubeCLT в настройке `EPMVSCodeExtension.CLT.path` расширения Embedded Project Manager.

Для отладки через OpenOCD добавьте `openocd` в `PATH` и выберите **STM32 (OpenOCD / ST-Link)** в панели **Run and Debug** перед нажатием **F5**. Профиль использует адаптер ST-Link и подбирает скрипт `target/*.cfg` по полю `Mcu.Family` из `.ioc`. Для неизвестного семейства VS Code запросит путь к скрипту при запуске отладки.

Опциональный `.gitignore` исключает каталоги `build/` и `target/`, файл `.mxproject` и локальные настройки `.vscode/settings.json`.

## Пример использования USART2 из Rust

В `Core/main.rs` найдите секцию `USER CODE 2` после вызова `MX_USART2_UART_Init()` и добавьте отправку сообщения между существующими маркерами. Дескриптор `huart2` создаёт конвертер, а сигнатуру `HAL_UART_Transmit` bindgen берёт из заголовков HAL.

```rust
/* USER CODE BEGIN 2 */
let mut message = *b"Hello from Rust!\r\n";
ffi::HAL_UART_Transmit(&raw mut huart2, message.as_mut_ptr(), message.len() as u16, 100);
/* USER CODE END 2 */
```

Соберите прошивку из корня проекта.

```powershell
cargo build
cargo build --release
```

Отладочная сборка создаёт `uart-demo.elf` и `uart-demo.map` в каталоге `target/thumbv7em-none-eabihf/debug/`, а сборка с `--release` — в `target/thumbv7em-none-eabihf/release/`. Запишите ELF на плату. Для проверки соедините TX периферии USART2 с RX адаптера USB–UART на 3,3 В и подключите общий GND. Откройте последовательный терминал (115200, 8N1) и нажмите Reset. В терминале появится строка `Hello from Rust!`.

## Повторная генерация

Переоткройте `.ioc` в CubeMX, чтобы он загрузил зарегистрированные скрипты. При следующем **Generate Code** скрипт `tools/cubemx_before.py` подготовит C-файлы, а `tools/cubemx_after.py` обновит Rust-код. Храните изменения в `Core/main.rs` внутри парных маркеров `USER CODE`. Экспорт сохраняет их содержимое и сообщает о конфликте, если заполненная секция исчезла или получила другой код со стороны C.

Если CubeMX уже сгенерировал файлы в `Core/Src`, а завершающий скрипт не выполнился, запустите экспорт из корня проекта и повторите сборку.

```powershell
python tools/cubemx.py after
cargo build
```
