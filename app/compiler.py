from .models import CompiledRuleset


class CompileError(Exception):
    pass


async def compile_ruleset(ruleset: dict) -> CompiledRuleset:
    """[Tasin] English ruleset -> CompiledRuleset. Raises CompileError."""
    raise CompileError("not implemented")
