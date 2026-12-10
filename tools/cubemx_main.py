"""Translate CubeMX HAL startup and application code into Rust."""
import re

from pycparser import c_ast as ast, c_parser


def identifier_type(decl):
    if not isinstance(decl, ast.TypeDecl) or not isinstance(decl.type, ast.IdentifierType):
        raise ValueError(f"Unsupported C type at {decl.coord}")
    return " ".join(decl.type.names)


def rust_type(name):
    return {"uint8_t": "u8", "uint32_t": "u32", "void": "core::ffi::c_void"}.get(name, f"ffi::{name}")


class Board:
    def __init__(self, markers, placements):
        self.markers = markers
        self.placements = placements
        self.handles = {}
        self.attributes = set()
        self.functions = set()
        self.external_rtos_init = False
        self.locals = {}
        self.constants = set()
        self.pointers = set()
        self.macros = set()
        self.volatile = set()
        self.global_arrays = {}
        self.arrays = {}

    def array(self, node):
        element = identifier_type(node.type.type)
        if element != "uint8_t" or node.storage != ["static"] or node.quals:
            raise ValueError(f"Unsupported array declaration at {node.coord}")
        if isinstance(node.init, ast.Constant) and node.init.type == "string" and node.type.dim is None:
            literal = 'b' + node.init.value[:-1] + r'\0"'
            size = f"{literal}.len()"
            value = f"*{literal}"
        elif isinstance(node.init, ast.InitList) and node.type.dim is None:
            size = str(len(node.init.exprs))
            value = "[" + ", ".join(self.expression(item) for item in node.init.exprs) + "]"
        elif node.init is None and node.type.dim is not None:
            size = self.expression(node.type.dim)
            value = f"[0; {size}]"
        else:
            raise ValueError(f"Unsupported array initializer at {node.coord}")
        self.arrays[node.name] = size
        return f"static mut {node.name}: [u8; {size}] = {value};"

    def condition(self, node):
        if isinstance(node, ast.UnaryOp) and node.op == "!":
            return f"!({self.condition(node.expr)})"
        if isinstance(node, ast.BinaryOp) and node.op == "&&":
            return f"({self.condition(node.left)}) && ({self.condition(node.right)})"
        value = self.expression(node)
        if isinstance(node, ast.BinaryOp) and node.op in ("==", "!=", ">="):
            return value
        if isinstance(node, ast.FuncCall) and node.name.name == "__HAL_PWR_GET_FLAG":
            return value
        return f"({value}) != 0"

    def expression(self, node, *, pointer=False):
        if isinstance(node, ast.ID):
            name = node.name
            if name in self.locals:
                return self.locals[name]
            if name in self.arrays:
                return name
            if name in self.volatile:
                return f"core::ptr::read_volatile(&raw const {name})"
            if name == "SDPath":
                return f"ffi::{name}"
            if name in self.placements:
                return f"{name}.0"
            if name in self.handles or name in self.attributes:
                return name
            if name == "NULL":
                return "core::ptr::null_mut()"
            if pointer or name.endswith("_GPIO_Port") or re.fullmatch(r"GPIO[A-K]", name):
                self.pointers.add(name)
                return f"ffi::mx_{name}()"
            if name.endswith("_IRQn") or name == "HAL_OK" or re.fullmatch(r"os[A-Z]\w*", name):
                return f"ffi::{name}"
            self.constants.add(name)
            return f"ffi::mx_{name}"
        if isinstance(node, ast.Constant) and node.type in ("int", "unsigned int", "unsigned long int"):
            number = re.sub(r"[uUlL]+$", "", node.value)
            return "0o" + number[1:] if re.fullmatch(r"0[0-7]+", number) else number
        if isinstance(node, ast.Constant) and node.type == "string":
            return f"c{node.value}.as_ptr()"
        if isinstance(node, ast.StructRef):
            base = self.expression(node.name)
            if node.type == "->":
                base = f"(*{base})"
            return f"{base}.{node.field.name}"
        if isinstance(node, ast.ArrayRef):
            return f"{self.expression(node.name)}[{self.expression(node.subscript)}]"
        if isinstance(node, ast.BinaryOp) and node.op in ("==", "!=", ">=", "|", "&", "*", "-"):
            lhs = self.expression(node.left)
            instance = isinstance(node.left, ast.StructRef) and node.left.field.name == "Instance"
            rhs = self.expression(node.right, pointer=instance)
            if node.op == "&" and isinstance(node.right, ast.ID) and node.right.name in self.constants:
                # The C header exports masks as enum constants even for byte-sized fields.
                return f"(({lhs} as u64) & ({rhs} as u64))"
            if node.op == "-" and isinstance(node.left, ast.FuncCall) and node.left.name.name == "HAL_GetTick":
                return f"{lhs}.wrapping_sub({rhs})"
            return f"({lhs} {node.op} {rhs})"
        if isinstance(node, ast.TernaryOp):
            return f"if {self.condition(node.cond)} {{ {self.expression(node.iftrue)} }} else {{ {self.expression(node.iffalse)} }}"
        if isinstance(node, ast.Assignment) and node.op == "=" and isinstance(node.lvalue, ast.ID) and node.lvalue.name in self.locals:
            var = self.locals[node.lvalue.name]
            return f"{{ {var} = {self.expression(node.rvalue)}; {var} }}"
        if isinstance(node, ast.Cast):
            typ = identifier_type(node.to_type.type)
            return f"({self.expression(node.expr)}) as ffi::{typ}"
        if isinstance(node, ast.UnaryOp):
            if node.op == "sizeof" and isinstance(node.expr, ast.ID):
                name = node.expr.name
                if name in self.arrays:
                    return self.arrays[name]
            if node.op == "&":
                attr = isinstance(node.expr, ast.ID) and node.expr.name in self.attributes
                return f"&raw {'const' if attr else 'mut'} {self.expression(node.expr)}"
        if isinstance(node, ast.FuncCall) and isinstance(node.name, ast.ID):
            name = node.name.name
            args = []
            for index, arg in enumerate(node.args.exprs if node.args else ()):
                if index == 0 and name in ("osThreadNew", "osTimerNew"):
                    if not isinstance(arg, ast.ID) or arg.name not in self.functions:
                        raise ValueError(f"Expected a local callback for {name} at {arg.coord}")
                    args.append(f"Some({arg.name})")
                    continue
                val = self.expression(arg)
                if isinstance(arg, ast.ID) and (arg.name in self.arrays or val == "ffi::SDPath"):
                    val = f"(&raw mut {val}).cast()"
                elif (isinstance(arg, ast.ID) and arg.name in self.constants
                      or isinstance(arg, ast.TernaryOp)
                      or isinstance(arg, (ast.BinaryOp, ast.UnaryOp)) and arg.op in ("sizeof", "-")):
                    val = f"({val}) as _"
                args.append(val)
            if name.startswith("__HAL_"):
                self.macros.add(name)
                name = "mx_" + name.lstrip("_")
            elif name in self.functions:
                return f"{name}({', '.join(args)})"
            elif name == "MX_FREERTOS_Init":
                self.external_rtos_init = True
                return "MX_FREERTOS_Init()"
            elif name == "memcmp":
                self.macros.add(name)
                name = "mx_memcmp"
            elif not re.fullmatch(r"(?:HAL_\w+|SCB_Enable[ID]Cache|__(?:en|dis)able_irq|MX_\w+_(?:Init|Process)|CDC_Transmit_FS|f_(?:mount|opendir|readdir|closedir)|os[A-Z]\w*)", name):
                raise ValueError(f"Unsupported startup call {name} at {node.coord}")
            return f"ffi::{name}({', '.join(args)})"
        raise ValueError(f"Unsupported C expression {type(node).__name__} at {node.coord}")

    def statements(self, nodes, indent):
        lines = []
        for node in nodes or ():
            if isinstance(node, ast.Decl) and isinstance(node.type, ast.ArrayDecl):
                line = self.array(node)
            elif isinstance(node, ast.Decl):
                typ = rust_type(identifier_type(node.type))
                if node.storage or node.quals:
                    raise ValueError(f"Unsupported local qualifiers at {node.coord}")
                if node.init is None or (isinstance(node.init, ast.InitList) and len(node.init.exprs) == 1
                        and isinstance(node.init.exprs[0], ast.Constant) and node.init.exprs[0].value == "0"):
                    value = "core::mem::zeroed()"
                else:
                    value = self.expression(node.init)
                self.locals[node.name] = node.name
                line = f"let mut {node.name}: {typ} = {value};"
            elif isinstance(node, ast.Assignment) and node.op == "=":
                instance = isinstance(node.lvalue, ast.StructRef) and node.lvalue.field.name == "Instance"
                val = self.expression(node.rvalue, pointer=instance)
                if not instance and not isinstance(node.rvalue, (ast.Constant, ast.FuncCall)):
                    val = f"({val}) as _" if isinstance(node.rvalue, ast.BinaryOp) else f"{val} as _"
                if isinstance(node.lvalue, ast.ID) and node.lvalue.name in self.volatile:
                    line = f"core::ptr::write_volatile(&raw mut {node.lvalue.name}, {val});"
                else:
                    line = f"{self.expression(node.lvalue)} = {val};"
            elif isinstance(node, ast.Cast) and identifier_type(node.to_type.type) == "void":
                line = f"let _ = {self.expression(node.expr)};"
            elif isinstance(node, ast.UnaryOp) and node.op == "p++":
                var = self.expression(node.expr)
                line = f"{var} = {var}.wrapping_add(1);"
            elif isinstance(node, ast.FuncCall) and isinstance(node.name, ast.ID) and node.name.name in self.markers:
                line = "// USER CODE " + self.markers[node.name.name]
            elif isinstance(node, ast.FuncCall):
                line = self.expression(node) + ";"
            elif isinstance(node, ast.If) and node.iffalse is None and isinstance(node.iftrue, ast.Compound):
                lines.append(indent + f"if {self.condition(node.cond)} {{")
                lines.extend(self.statements(node.iftrue.block_items, indent + "    "))
                line = "}"
            elif isinstance(node, (ast.While, ast.For)) and isinstance(node.stmt, ast.Compound):
                if isinstance(node, ast.For) and any(x is not None for x in (node.init, node.cond, node.next)):
                    raise ValueError(f"Unsupported C for-loop at {node.coord}")
                if node.cond is None or isinstance(node.cond, ast.Constant) and node.cond.value == "1":
                    line = "loop {"
                else:
                    line = f"while {self.condition(node.cond)} {{"
                lines.append(indent + line)
                lines.extend(self.statements(node.stmt.block_items, indent + "    ")
                             or [indent + "    core::hint::spin_loop();"])
                line = "}"
            else:
                raise ValueError(f"Unsupported C statement {type(node).__name__} at {node.coord}")
            lines.append(indent + line)
        return lines

    def function(self, node):
        decl = node.decl
        return_type = identifier_type(decl.type.type)
        if return_type != "void" and (decl.name, return_type) != ("main", "int"):
            raise ValueError(f"Unsupported return type for {decl.name}")
        self.locals = {}
        self.arrays = self.global_arrays.copy()
        params = []
        callback = False
        for param in decl.type.args.params:
            if isinstance(param, ast.Typename) and identifier_type(param.type) == "void":
                continue
            ptr = isinstance(param.type, ast.PtrDecl)
            typ = identifier_type(param.type.type if ptr else param.type)
            callback |= ptr and typ == "void"
            name = "_" + param.name if typ == "void" or not node.body.block_items else param.name
            self.locals[param.name] = name
            params.append(f"{name}: {'*mut ' if ptr else ''}{rust_type(typ)}")
        exported = "static" not in decl.storage and decl.name != "MPU_Config"
        abi = 'extern "C" ' if exported or callback else ""
        lines = ["#[no_mangle]"] if exported else []
        body = self.statements(node.body.block_items, "    ")
        if decl.name == "main":
            lines.append('pub unsafe extern "C" fn main() -> ! {')
        else:
            lines.append(f"unsafe {abi}fn {decl.name}({', '.join(params)}) {{")
        lines.extend(body)
        lines.append("}")
        return "\n".join(lines)

    def global_variable(self, node):
        if isinstance(node.type, ast.ArrayDecl):
            return self.array(node)
        typ = identifier_type(node.type)
        if node.storage == ["static"] and node.quals == ["volatile"]:
            value = self.expression(node.init) if node.init is not None else "unsafe { core::mem::zeroed() }"
            self.volatile.add(node.name)
            return f"static mut {node.name}: {rust_type(typ)} = {value};"
        if node.name in self.placements and node.storage == ["static"] and node.init is None:
            section, alignment = self.placements[node.name]
            wrapper = f"Aligned_{node.name}"
            self.handles[node.name] = typ
            return (f"#[repr(C, align({alignment}))]\nstruct {wrapper}({rust_type(typ)});\n"
                    f"#[link_section = \"{section}\"]\nstatic mut {node.name}: {wrapper} = unsafe {{ core::mem::zeroed() }};")
        handle = typ.endswith("HandleTypeDef") or re.fullmatch(r"os\w+Id_t", typ)
        if node.init is None and not node.storage and handle:
            self.handles[node.name] = typ
            return f"#[no_mangle]\nstatic mut {node.name}: ffi::{typ} = unsafe {{ core::mem::zeroed() }};"
        if (re.fullmatch(r"os\w+Attr_t", typ) and "const" in node.quals and
                isinstance(node.init, ast.InitList)):
            self.attributes.add(node.name)
            lines = [f"#[no_mangle]\nstatic mut {node.name}: ffi::{typ} = ffi::{typ} {{"]
            for item in node.init.exprs:
                if not (isinstance(item, ast.NamedInitializer) and len(item.name) == 1
                        and isinstance(item.name[0], ast.ID)):
                    raise ValueError(f"Expected a designated initializer at {item.coord}")
                lines.append(f"    {item.name[0].name}: {self.expression(item.expr)},")
            return "\n".join([*lines, "    ..unsafe { core::mem::zeroed() }", "};"])
        raise ValueError(f"Unexpected global {node.name} in main.c at {node.coord}")

    def bindings(self):
        # Only the vendor headers can expand these C macros. Keep pointer types,
        # constant folding, volatile accesses and clock-enable readbacks intact.
        lines = []
        if self.constants:
            lines.append("enum {")
            lines.extend(f"    mx_{name} = {name}," for name in sorted(self.constants))
            lines.append("};")
        for name in sorted(self.pointers):
            lines.append(f"typedef __typeof__({name}) mx_{name}_ptr;")
            lines.append(f"static inline mx_{name}_ptr mx_{name}(void) {{ return {name}; }}")
        for name in sorted(self.macros):
            symbol = "mx_" + name.lstrip("_")
            if name == "memcmp":
                lines.append("static inline int mx_memcmp(const void *a, const void *b, size_t n) { return memcmp(a, b, n); }")
            elif re.fullmatch(r"__HAL_RCC_\w+_CLK_ENABLE", name):
                lines.append(f"static inline void {symbol}(void) {{ {name}(); }}")
            elif name == "__HAL_PWR_VOLTAGESCALING_CONFIG":
                lines.append(f"static inline void {symbol}(uint32_t scale) {{ {name}(scale); }}")
            elif name == "__HAL_PWR_GET_FLAG":
                lines.append(f"static inline _Bool {symbol}(uint32_t flag) {{ return {name}(flag) != 0; }}")
            else:
                raise ValueError(f"Unsupported function-like HAL macro: {name}")
        return "\n".join(lines)


def translate(source, markers):
    source = re.sub(r"(?m)^[ \t]*#include[^\n]*", "", source)
    # The optional Cube assertion callback has no effect unless the HAL calls it.
    source = re.sub(r"#ifdef USE_FULL_ASSERT\s*(void\s+assert_failed\b[^#]+)#endif", r"\1", source)
    if re.search(r"(?m)^\s*#", source):
        raise ValueError("Unsupported conditional in CubeMX main.c")
    placements = {}

    def placement(match):
        declaration, name, section, alignment = match.groups()
        placements[name] = section, alignment
        return declaration

    source = re.sub(
        r'^(static\s+\w+\s+(\w+))\s+__attribute__\s*\(\(\s*section\("([.\w]+)"\),\s*aligned\((\d+)\)\s*\)\)(?=\s*;)',
        placement, source, flags=re.M,
    )
    types = sorted(set(re.findall(r"\b(?:\w+(?:TypeDef|_t)|FATFS|FRESULT|DIR|FILINFO)\b", source)))
    prelude = "\n".join(f"typedef unsigned int {typ};" for typ in types)
    try:
        tree = c_parser.CParser().parse(prelude + "\n" + source, filename="main.c")
    except c_parser.ParseError as error:
        raise ValueError(f"Could not parse CubeMX main.c: {error}") from error
    board = Board(markers, placements)
    board.functions = {node.decl.name for node in tree.ext if isinstance(node, ast.FuncDef)}
    globals_ = []
    for node in tree.ext:
        if isinstance(node, ast.Decl) and not isinstance(node.type, ast.FuncDecl):
            globals_.append(board.global_variable(node))
        elif not isinstance(node, (ast.Decl, ast.Typedef, ast.FuncDef)):
            raise ValueError(f"Unsupported declaration at {node.coord}")
    board.global_arrays = board.arrays
    functions = {node.decl.name: board.function(node) for node in tree.ext if isinstance(node, ast.FuncDef)}
    if "main" not in functions:
        raise ValueError("Missing complete CubeMX main. Finish Generate Code before running the after hook.")
    if board.external_rtos_init:
        globals_.append('extern "C" {\n    fn MX_FREERTOS_Init();\n}')
    return functions.pop("main"), "\n\n".join([*globals_, *functions.values()]), board.bindings()
