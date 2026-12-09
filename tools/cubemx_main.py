"""Translate the CubeMX HAL startup dialect used on STM32H743 into Rust."""
import re

from pycparser import c_ast as ast, c_parser


def identifier_type(decl):
    if not isinstance(decl, ast.TypeDecl) or not isinstance(decl.type, ast.IdentifierType):
        raise ValueError(f"Unsupported C type at {decl.coord}")
    return " ".join(decl.type.names)


class Board:
    def __init__(self, markers):
        self.markers = markers
        self.handles = {}
        self.attributes = set()
        self.functions = set()
        self.external_rtos_init = False
        self.locals = {}
        self.constants = set()
        self.pointers = set()
        self.macros = set()

    def expression(self, node, *, pointer=False):
        if isinstance(node, ast.ID):
            name = node.name
            if name in self.locals:
                return self.locals[name]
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
        if isinstance(node, ast.BinaryOp) and node.op in ("==", "!=", "|", "*"):
            lhs = self.expression(node.left)
            instance = isinstance(node.left, ast.StructRef) and node.left.field.name == "Instance"
            rhs = self.expression(node.right, pointer=instance)
            return f"{lhs} {node.op} {rhs}"
        if isinstance(node, ast.Cast):
            typ = identifier_type(node.to_type.type)
            return f"({self.expression(node.expr)}) as ffi::{typ}"
        if isinstance(node, ast.UnaryOp):
            if node.op == "&":
                attr = isinstance(node.expr, ast.ID) and node.expr.name in self.attributes
                return f"&raw {'const' if attr else 'mut'} {self.expression(node.expr)}"
            if (node.op == "!" and isinstance(node.expr, ast.FuncCall)
                    and isinstance(node.expr.name, ast.ID) and node.expr.name.name == "__HAL_PWR_GET_FLAG"):
                return f"!{self.expression(node.expr)}"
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
                if isinstance(arg, ast.ID) and arg.name in self.constants:
                    val += " as _"
                args.append(val)
            if name.startswith("__HAL_"):
                self.macros.add(name)
                name = "mx_" + name.lstrip("_")
            elif name in self.functions:
                return f"{name}({', '.join(args)})"
            elif name == "MX_FREERTOS_Init":
                self.external_rtos_init = True
                return "MX_FREERTOS_Init()"
            elif not re.fullmatch(r"(?:HAL_\w+|SCB_Enable[ID]Cache|__disable_irq|MX_\w+_Init|os[A-Z]\w*)", name):
                raise ValueError(f"Unsupported startup call {name} at {node.coord}")
            return f"ffi::{name}({', '.join(args)})"
        raise ValueError(f"Unsupported C expression {type(node).__name__} at {node.coord}")

    def statements(self, nodes, indent):
        lines = []
        for node in nodes or ():
            if isinstance(node, ast.Decl):
                typ = identifier_type(node.type)
                if not (isinstance(node.init, ast.InitList) and len(node.init.exprs) == 1
                        and isinstance(node.init.exprs[0], ast.Constant) and node.init.exprs[0].value == "0"):
                    raise ValueError(f"Expected a zero-initialized local at {node.coord}")
                self.locals[node.name] = node.name
                line = f"let mut {node.name}: ffi::{typ} = core::mem::zeroed();"
            elif isinstance(node, ast.Assignment) and node.op == "=":
                instance = isinstance(node.lvalue, ast.StructRef) and node.lvalue.field.name == "Instance"
                val = self.expression(node.rvalue, pointer=instance)
                if not instance and not isinstance(node.rvalue, (ast.Constant, ast.FuncCall)):
                    val = f"({val}) as _" if isinstance(node.rvalue, ast.BinaryOp) else f"{val} as _"
                line = f"{self.expression(node.lvalue)} = {val};"
            elif isinstance(node, ast.FuncCall) and isinstance(node.name, ast.ID) and node.name.name in self.markers:
                line = "// USER CODE " + self.markers[node.name.name]
            elif isinstance(node, ast.FuncCall):
                line = self.expression(node) + ";"
            elif isinstance(node, ast.If) and node.iffalse is None and isinstance(node.iftrue, ast.Compound):
                lines.append(indent + f"if {self.expression(node.cond)} {{")
                lines.extend(self.statements(node.iftrue.block_items, indent + "    "))
                line = "}"
            elif isinstance(node, (ast.While, ast.For)) and isinstance(node.stmt, ast.Compound):
                if isinstance(node, ast.For) and any(x is not None for x in (node.init, node.cond, node.next)):
                    raise ValueError(f"Unsupported C for-loop at {node.coord}")
                if node.cond is None or isinstance(node.cond, ast.Constant) and node.cond.value == "1":
                    line = "loop {"
                else:
                    line = f"while {self.expression(node.cond)} {{"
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
        params = []
        callback = False
        for param in decl.type.args.params:
            if isinstance(param, ast.Typename) and identifier_type(param.type) == "void":
                continue
            ptr = isinstance(param.type, ast.PtrDecl)
            typ = identifier_type(param.type.type if ptr else param.type)
            types = {"uint8_t": "u8", "uint32_t": "u32", "void": "core::ffi::c_void"}
            rust_type = types.get(typ, f"ffi::{typ}")
            callback |= ptr and typ == "void"
            name = "_" + param.name if typ == "void" or not node.body.block_items else param.name
            self.locals[param.name] = name
            params.append(f"{name}: {'*mut ' if ptr else ''}{rust_type}")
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
        typ = identifier_type(node.type)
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
            if re.fullmatch(r"__HAL_RCC_\w+_CLK_ENABLE", name):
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
    types = sorted(set(re.findall(r"\b\w+(?:TypeDef|_t)\b", source)))
    prelude = "\n".join(f"typedef unsigned int {typ};" for typ in types)
    try:
        tree = c_parser.CParser().parse(prelude + "\n" + source, filename="main.c")
    except c_parser.ParseError as error:
        raise ValueError(f"Could not parse CubeMX main.c: {error}") from error
    board = Board(markers)
    board.functions = {node.decl.name for node in tree.ext if isinstance(node, ast.FuncDef)}
    globals_ = []
    for node in tree.ext:
        if isinstance(node, ast.Decl) and not isinstance(node.type, ast.FuncDecl):
            globals_.append(board.global_variable(node))
        elif not isinstance(node, (ast.Decl, ast.Typedef, ast.FuncDef)):
            raise ValueError(f"Unsupported declaration at {node.coord}")
    functions = {node.decl.name: board.function(node) for node in tree.ext if isinstance(node, ast.FuncDef)}
    if "main" not in functions:
        raise ValueError("Missing complete CubeMX main. Finish Generate Code before running the after hook.")
    if board.external_rtos_init:
        globals_.append('extern "C" {\n    fn MX_FREERTOS_Init();\n}')
    return functions.pop("main"), "\n\n".join([*globals_, *functions.values()]), board.bindings()
