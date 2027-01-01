# The PowerShell language adapter (BL-207 AP-3, sections 5.3 and 7.1).
#
#   adapter.ps1 <job.json> | --version
#
# One run answers one job: dot-sources, function definitions and calls of the
# PowerShell files the job binds, read with the host's own parser. It loads no
# module, starts no process, and runs and loads none of the sources: a file
# whose parsing could load something is reported and not parsed. What the
# source does not decide is a gap with its place, never a guess.
$env:PSModulePath = "$PSHOME\Modules"
$PSModuleAutoLoadingPreference = 'None'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$PSStyle.OutputRendering = 'PlainText'
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$ID = 'powershell'
$VERSION = '2'
$PROTOCOL_VERSION = 4
$METHOD = 'ast'
$IGNORE_CASE = [System.StringComparer]::OrdinalIgnoreCase

# Why a place has no link.
$NOWHERE = 'no function in scope here has this name'
$SEVERAL = 'more than one definition is in scope, and the source does not decide which one runs'
$UNSURE = 'its definition in a script block may not be in effect here'
$CONDITIONAL = 'its definition is conditional and may not be in effect here'
$DEPENDS = 'it depends on a dot-source that is not resolved'
$ALIASED = 'PowerShell has an alias of this name, which comes before a function'
$NAMELESS = 'the command has no static name'
$COMPUTED = 'the path of the dot-source is computed'
$ABSENT = 'the dot-source names no PowerShell file of the candidate'
$UNMODELED = 'the members of a type are not analyzed'

# The parser loads what these name, so they are looked for in the text, in
# comments and strings too: a file too many is a visible gap. A configuration
# is the word, a name and a block; where the name is quoted or computed and
# can run over lines, the word at the start of a statement is enough.
$GAP = '(?:\s|`|<#.*?#>|#[^\n]*\n)'
$BARE = '(?:`.|[^\s{}`''"($@\u2018-\u201E])'
$OPEN = '[''"($@\u2018-\u201E]'
$LOADING = [regex]::new(
    "using$GAP+(?:module|assembly)\b|" +
    "(?<![\w`$.-])configuration$GAP+(?:$BARE+$GAP*\{|$BARE*$OPEN[^\n]*?(?:\n\s*)?\{)|" +
    "(?<=(?:^|[\n;{}()\]|&=`]|#>)\s*)configuration$GAP+$BARE*$OPEN", 'IgnoreCase, Singleline, CultureInvariant')

# What a walk needs of one syntax tree, in source order.
class Walker : System.Management.Automation.Language.AstVisitor2 {
    [System.Collections.Generic.List[object]] $found = [System.Collections.Generic.List[object]]::new()

    [System.Management.Automation.Language.AstVisitAction] VisitCommand([System.Management.Automation.Language.CommandAst]$node) {
        $this.found.Add($node)
        return [System.Management.Automation.Language.AstVisitAction]::Continue
    }

    [System.Management.Automation.Language.AstVisitAction] VisitFunctionDefinition([System.Management.Automation.Language.FunctionDefinitionAst]$node) {
        $this.found.Add($node)
        return [System.Management.Automation.Language.AstVisitAction]::Continue
    }

    [System.Management.Automation.Language.AstVisitAction] VisitTypeDefinition([System.Management.Automation.Language.TypeDefinitionAst]$node) {
        $this.found.Add($node)
        return [System.Management.Automation.Language.AstVisitAction]::Continue
    }
}

# A function of the candidate. Its key counts the definitions of one qualified
# name in source order, so a second one is a node of its own.
class Declared {
    [string] $path = ''
    [string] $name = ''
    [string] $key = ''
    [string] $native = ''
    [object] $span
    [Declared] $parent
}

# What one statement brings into a scope: a function, all a dot-sourced file
# brings, or, with neither, what nobody knows.
class Brought {
    [int] $at
    [Declared] $function
    [string] $file = ''
    # Under what it is in effect after its statement; empty: always.
    [string] $under = ''
    # Where that is known to hold: the block the statement is in, after it.
    [object] $region
    # Made in a script block, which may have a scope of its own.
    [bool] $leaked
}

# Where a definition is in effect: a script, a function body or a script block.
class Scope {
    # Of the script itself only.
    [string] $path = ''
    [Scope] $outer
    # The function whose body it is, or is in.
    [Declared] $function
    # Of a script block, which can also run in the scope of who calls it.
    [bool] $block
    [System.Collections.Generic.List[Brought]] $brings = [System.Collections.Generic.List[Brought]]::new()
    # All of it with the dot-sourced files', in order; by name; and which of
    # them are unknown.
    [Brought[]] $all
    [System.Collections.Generic.Dictionary[string, object]] $named
    [System.Collections.Generic.List[int]] $unknown
}

# One command that is no dot-source, and what its name can mean.
class Call {
    [object] $node
    [string] $name = ''
    [Scope] $scope
    [Declared] $function
    [object[]] $loops
    [string[]] $conditions
    [System.Collections.Generic.List[Declared]] $targets = [System.Collections.Generic.List[Declared]]::new()
    [bool] $depends
    [bool] $unsure
    # Under what its targets are in effect, and whether that is all it has.
    [System.Collections.Generic.List[string]] $under = [System.Collections.Generic.List[string]]::new()
    [bool] $open
    # Decided in the scope of a function or block, which comes before its
    # caller's.
    [bool] $settled
}

class Dot {
    [object] $node
    [string[]] $conditions
    # Empty with a reason why.
    [string] $file = ''
    [string] $why = ''
}

class Source {
    [string] $path = ''
    [byte[]] $bytes
    [string] $text = ''
    [string[]] $lines
    [bool] $ascii
    # Why it has no facts, and where.
    [string] $unread = ''
    [object] $unreadAt
    [Scope] $script
    [System.Collections.Generic.List[Declared]] $functions = [System.Collections.Generic.List[Declared]]::new()
    [System.Collections.Generic.List[Scope]] $inner = [System.Collections.Generic.List[Scope]]::new()
    [System.Collections.Generic.List[Call]] $calls = [System.Collections.Generic.List[Call]]::new()
    [System.Collections.Generic.List[Dot]] $dots = [System.Collections.Generic.List[Dot]]::new()
    [System.Collections.Generic.List[object]] $types = [System.Collections.Generic.List[object]]::new()
}

# --- Places ------------------------------------------------------------------

# The parser counts UTF-16 units, the Observer UTF-8 bytes; both from 1, and a
# byte order mark counts in neither.
function Get-Column([Source]$Source, [int]$Line, [int]$Column) {
    if ($Source.ascii) { return $Column }
    return 1 + [System.Text.Encoding]::UTF8.GetByteCount($Source.lines[$Line - 1].Substring(0, $Column - 1))
}

function Get-Span([Source]$Source, $Extent) {
    return [ordered]@{
        start_line   = $Extent.StartLineNumber
        start_column = Get-Column $Source $Extent.StartLineNumber $Extent.StartColumnNumber
        end_line     = $Extent.EndLineNumber
        end_column   = Get-Column $Source $Extent.EndLineNumber $Extent.EndColumnNumber
    }
}

# The span of the characters $Start to $End of the text.
function Get-TextSpan([Source]$Source, [int]$Start, [int]$End) {
    $span = [ordered]@{}
    foreach ($place in @('start', $Start), @('end', $End)) {
        $before = $Source.text.Substring(0, $place[1])
        $line = 1 + $before.Length - $before.Replace("`n", '').Length
        $span["$($place[0])_line"] = $line
        $span["$($place[0])_column"] = Get-Column $Source $line ($before.Length - $before.LastIndexOf([char]10))
    }
    return $span
}

# One line of source text for people.
function Get-Excerpt([string]$Text) {
    $line = [regex]::Replace($Text, '\s+', ' ').Trim()
    if ($line.Length -gt 200) { return $line.Substring(0, 199) + [char]0x2026 }
    return $line
}

# --- One file ----------------------------------------------------------------

# The path a dot-source names, from the repository root, or '' when it is
# computed. Static is what follows from the place of the file alone:
# $PSScriptRoot, literal text and Join-Path of both. A relative path is not:
# it starts at the working directory.
function Get-DotPath($Node, [string]$Directory, [bool]$OwnJoin) {
    $text = Get-PathText $Node $OwnJoin
    if ($null -eq $text -or -not $text.StartsWith([char]0) -or $text.IndexOfAny([char[]]'*?[]') -ge 0) { return '' }
    $rest = $text.Substring(1)
    # Beside the directory of the repository, not in it.
    if ($Directory -eq '' -and $rest -cnotmatch '^[/\\]') { return '' }
    $parts = [System.Collections.Generic.List[string]]::new()
    foreach ($part in "$Directory$rest".Split([char[]]'/\')) {
        if ($part -eq '' -or $part -eq '.') { continue }
        if ($part -ne '..') { $parts.Add($part); continue }
        if ($parts.Count -eq 0) { return '' }
        $parts.RemoveAt($parts.Count - 1)
    }
    return [string]::Join('/', $parts)
}

# Literal text, with NUL for $PSScriptRoot; null when it is neither.
function Get-PathText($Node, [bool]$OwnJoin) {
    switch ($Node.GetType().Name) {
        'StringConstantExpressionAst' { return $Node.Value }
        'VariableExpressionAst' {
            if ($Node.VariablePath.UserPath -eq 'PSScriptRoot' -and -not $Node.Splatted) { return "`0" }
        }
        'ExpandableStringExpressionAst' {
            $places = [regex]::new('\$(?:PSScriptRoot\b|\{PSScriptRoot\})', 'IgnoreCase')
            if ($places.Count($Node.Value) -ne $Node.NestedExpressions.Count) { return $null }
            return $places.Replace($Node.Value, "`0")
        }
        'ParenExpressionAst' {
            $pipeline = $Node.Pipeline
            if ($pipeline -is [System.Management.Automation.Language.PipelineAst] -and $pipeline.PipelineElements.Count -eq 1) {
                return Get-PathText $pipeline.PipelineElements[0] $OwnJoin
            }
        }
        'CommandExpressionAst' { return Get-PathText $Node.Expression $OwnJoin }
        'CommandAst' {
            if ($OwnJoin -or $Node.GetCommandName() -ne 'Join-Path') { return $null }
            $joined = [System.Collections.Generic.List[string]]::new()
            for ($at = 1; $at -lt $Node.CommandElements.Count; $at++) {
                $element = $Node.CommandElements[$at]
                if ($element -is [System.Management.Automation.Language.CommandParameterAst]) {
                    # Only in the order of the parts.
                    if ($joined.Count -gt 1 -or $element.ParameterName -ne @('Path', 'ChildPath')[$joined.Count]) { return $null }
                    if ($null -eq $element.Argument) { continue }
                    $element = $element.Argument
                }
                $part = Get-PathText $element $OwnJoin
                if ($null -eq $part -or ($joined.Count -gt 0 -and $part.Contains([char]0))) { return $null }
                $joined.Add($part)
            }
            if ($joined.Count -ge 2) { return [string]::Join('/', $joined) }
        }
    }
    return $null
}

# The condition the statement $Around puts on $Inside, a part of it, or ''.
function Get-Condition($Around, $Inside) {
    $is = { param($part) [object]::ReferenceEquals($part, $Inside) }
    switch ($Around.GetType().Name) {
        'IfStatementAst' {
            foreach ($clause in $Around.Clauses) {
                if (& $is $clause.Item1) { return '' }
                if (& $is $clause.Item2) { return "if ($($clause.Item1.Extent.Text))" }
            }
            return 'else'
        }
        'WhileStatementAst' { if (-not (& $is $Around.Condition)) { return "while ($($Around.Condition.Extent.Text))" } }
        'ForStatementAst' { if (-not (& $is $Around.Initializer)) { return 'for' } }
        'ForEachStatementAst' {
            if (-not (& $is $Around.Condition)) { return "foreach ($($Around.Variable.Extent.Text) in $($Around.Condition.Extent.Text))" }
        }
        'SwitchStatementAst' { if (-not (& $is $Around.Condition)) { return "switch ($($Around.Condition.Extent.Text))" } }
        'TryStatementAst' { if (& $is $Around.Body) { return 'try' } }
        'CatchClauseAst' { return 'catch' }
        'TrapStatementAst' { return 'trap' }
        'PipelineChainAst' {
            if (& $is $Around.RhsPipeline) { return "$($Around.LhsPipelineChain.Extent.Text) $($Around.Operator -eq 'AndAnd' ? '&&' : '||')" }
        }
    }
    return ''
}

# The conditions the source puts on $Node within its function, outermost first.
function Get-Conditions($Node) {
    $conditions = [System.Collections.Generic.List[string]]::new()
    $inside = $Node
    for ($around = $Node.Parent; $null -ne $around; $around = $around.Parent) {
        if ($around -is [System.Management.Automation.Language.FunctionDefinitionAst]) { break }
        $condition = Get-Condition $around $inside
        if ($condition) { $conditions.Insert(0, (Get-Excerpt $condition)) }
        $inside = $around
    }
    return , $conditions
}

# The scope a syntax node makes or is in. $Known: the scopes of its file by
# node, the functions among them by their definition.
function Get-Scope([Source]$Source, $Node, $Known) {
    while ($null -ne $Node) {
        if ($Known.scopes.ContainsKey($Node)) { return $Known.scopes[$Node] }
        $function = $Node -is [System.Management.Automation.Language.FunctionDefinitionAst]
        if ($function -or $Node -is [System.Management.Automation.Language.ScriptBlockExpressionAst]) {
            $scope = [Scope]::new()
            $scope.outer = Get-Scope $Source $Node.Parent $Known
            $scope.block = -not $function
            # The body of a method has no node.
            $scope.function = $function -and $Known.functions.ContainsKey($Node) ? $Known.functions[$Node] : $scope.outer.function
            $Known.scopes[$Node] = $scope
            $Source.inner.Add($scope)
            return $scope
        }
        $Node = $Node.Parent
    }
    return $Source.script
}

# Say that $Node, in the statement $Statement, brings $Function or what $File
# has into $Scope; neither: something unknown. $Within: the function or block
# that does so in a scope around its own, or ''.
function Add-Brought([Scope]$Scope, $Node, $Statement, [Declared]$Function, [string]$File, [string]$Within) {
    # What is first in a chain, or assigned, runs when the whole does.
    while (($Statement.Parent -is [System.Management.Automation.Language.PipelineChainAst] -and
            [object]::ReferenceEquals($Statement.Parent.LhsPipelineChain, $Statement)) -or
        $Statement.Parent -is [System.Management.Automation.Language.AssignmentStatementAst]) { $Statement = $Statement.Parent }
    $body = $Statement.Parent
    $region = $null
    $under = ''
    if ($body -is [System.Management.Automation.Language.NamedBlockAst]) {
        # Those of a script with several parts do not run in their order; only
        # `begin` runs before the others.
        $parts = $body.Parent
        $region = [object]::ReferenceEquals($body, $parts.BeginBlock) -and $null -eq $parts.CleanBlock ? $parts.Extent : $body.Extent
        if ($null -ne $parts.BeginBlock -or $null -ne $parts.ProcessBlock -or $null -ne $parts.CleanBlock) {
            $under = "$($body.BlockKind)".ToLowerInvariant()
        }
    } else {
        if ($body -is [System.Management.Automation.Language.StatementBlockAst]) { $region = $body.Extent }
        $under = [string]::Join('; ', (Get-Conditions $Node))
        if ($under -eq '') { $under = 'a block of its own' }
    }
    if ($Within -ne '') { $under = $under -eq '' ? $Within : "$Within; $under" }
    $leaked = $false
    while ($true) {
        $brought = [Brought]::new()
        $brought.at = $Node.Extent.StartOffset
        $brought.function = $Function
        $brought.file = $File
        $brought.under = $under
        $brought.region = $region
        $brought.leaked = $leaked
        $Scope.brings.Add($brought)
        if (-not $Scope.block) { return }
        $Scope = $Scope.outer
        $leaked = $true
    }
}

# Read one file, or say in `unread` why it has no facts.
function Read-Source([string]$Path, [byte[]]$Bytes) {
    $source = [Source]::new()
    $source.path = $Path
    $source.bytes = $Bytes
    $source.script = [Scope]::new()
    $source.script.path = $Path
    try { $source.text = [System.Text.UTF8Encoding]::new($false, $true).GetString($Bytes).TrimStart([char]0xFEFF) } catch {
        $source.unread = 'its text is not UTF-8'
        return $source
    }
    if ($source.text.Replace("`r`n", '').Contains("`r")) {
        $source.unread = 'a lone carriage return: its lines are not the file''s'
        return $source
    }
    $source.lines = $source.text.Split([char]10)
    $source.ascii = [System.Text.Encoding]::UTF8.GetByteCount($source.text) -eq $source.text.Length
    $loading = $LOADING.Match($source.text)
    if ($loading.Success) {
        $source.unread = 'not parsed: it may load a module, an assembly or a configuration'
        $source.unreadAt = Get-TextSpan $source $loading.Index ($loading.Index + $loading.Length)
        return $source
    }
    $tokens = $null
    $errors = $null
    $tree = [System.Management.Automation.Language.Parser]::ParseInput($source.text, $Path, [ref]$tokens, [ref]$errors)
    if ($errors.Count -gt 0) {
        $source.unread = Get-Excerpt $errors[0].Message
        $source.unreadAt = Get-Span $source $errors[0].Extent
        return $source
    }
    $walker = [Walker]::new()
    $tree.Visit($walker)
    Read-Statements $source $walker.found $tokens
    return $source
}

function Read-Statements([Source]$Source, $Found, $Tokens) {
    $known = @{
        scopes    = [System.Collections.Generic.Dictionary[object, Scope]]::new()
        functions = [System.Collections.Generic.Dictionary[object, Declared]]::new()
    }
    $slash = $Source.path.LastIndexOf('/')
    $directory = $slash -lt 0 ? '' : $Source.path.Substring(0, $slash)
    $counted = [System.Collections.Generic.Dictionary[string, int]]::new($IGNORE_CASE)
    $ownJoin = $false
    foreach ($node in $Found) {
        if ($node -is [System.Management.Automation.Language.TypeDefinitionAst]) { $Source.types.Add($node); continue }
        if ($node -isnot [System.Management.Automation.Language.FunctionDefinitionAst]) { continue }
        if ($node.Parent -is [System.Management.Automation.Language.FunctionMemberAst]) { continue }
        $scope = Get-Scope $Source $node.Parent $known
        $declared = [Declared]::new()
        $declared.path = $Source.path
        # `function script:Name` defines Name, and in that scope.
        $modifier, $name = $node.Name -match '^(global|script|local|private):(.+)$' ? $Matches[1], $Matches[2] : '', $node.Name
        $declared.name = $name
        $declared.native = $node.IsFilter ? 'filter' : 'function'
        $declared.parent = $scope.function
        $qualified = $null -eq $declared.parent ? $name : $declared.parent.key.Substring($Source.path.Length + 4) + ".$name"
        $count = 0
        $null = $counted.TryGetValue($qualified, [ref]$count)
        $counted[$qualified] = ++$count
        $declared.key = "Os:$($Source.path)#$qualified" + ($count -gt 1 ? "@$count" : '')
        $declared.span = Get-Span $Source (Get-NameExtent $node $Tokens)
        $Source.functions.Add($declared)
        $known.functions[$node] = $declared
        if ($name -eq 'Join-Path') { $ownJoin = $true }
        if ($modifier -in 'global', 'script') {
            $within = [object]::ReferenceEquals($scope, $Source.script) ? '' :
                $null -eq $declared.parent ? 'a script block' : "function $($declared.parent.name)"
            Add-Brought $Source.script $node $node $declared '' $within
        } else { Add-Brought $scope $node $node $declared '' '' }
    }
    foreach ($node in $Found) {
        if ($node -isnot [System.Management.Automation.Language.CommandAst]) { continue }
        $scope = Get-Scope $Source $node.Parent $known
        $conditions = Get-Conditions $node
        $loops = [System.Collections.Generic.List[object]]::new()
        for ($around = $node.Parent; $null -ne $around; $around = $around.Parent) {
            if ($around -is [System.Management.Automation.Language.FunctionDefinitionAst]) { break }
            if ($around -is [System.Management.Automation.Language.LabeledStatementAst]) { $loops.Add($around.Extent) }
        }
        $callee = $node.CommandElements[0]
        $name = $node.GetCommandName()
        # `. Name` runs a function; with a path or anything computed it is a
        # dot-source.
        if ($node.InvocationOperator -eq 'Dot' -and $callee -isnot [System.Management.Automation.Language.ScriptBlockExpressionAst] -and
            ($null -eq $name -or $name -match '[/\\]|\.ps1$')) {
            $dot = [Dot]::new()
            $dot.node = $callee
            $dot.conditions = $conditions
            $path = Get-DotPath $callee $directory $ownJoin
            if ($path -eq '') { $dot.why = $COMPUTED } elseif (-not $PATHS.TryGetValue($path, [ref]$path)) { $dot.why = $ABSENT } else {
                $dot.file = $path
            }
            $Source.dots.Add($dot)
            Add-Brought $scope $node $node.Parent $null $dot.file ''
            continue
        }
        $call = [Call]::new()
        $call.node = $callee
        $call.name = $name
        $call.scope = $scope
        $call.function = $scope.function
        $call.loops = $loops
        $call.conditions = $conditions
        $Source.calls.Add($call)
    }
}

# The place of a function's name: the first token after its keyword that is
# none of a comment or a line break.
function Get-NameExtent($Node, $Tokens) {
    $low = 0
    $high = $Tokens.Count - 1
    while ($low -lt $high) {
        $middle = ($low + $high) -shr 1
        if ($Tokens[$middle].Extent.StartOffset -lt $Node.Extent.StartOffset) { $low = $middle + 1 } else { $high = $middle }
    }
    do { $low++ } while ($Tokens[$low].Kind -in 'Comment', 'NewLine', 'LineContinuation')
    return $Tokens[$low].Extent
}

# --- What a call means -------------------------------------------------------

function Get-Source([string]$Path) {
    if (-not $SOURCES.ContainsKey($Path)) { $SOURCES[$Path] = Read-Source $Path $BYTES[$Path] }
    return $SOURCES[$Path]
}

# All that is brought into $Scope, in order, the dot-sourced files' functions
# at the place of their dot-source. $Open: the files this one is brought by.
function Get-Brought([Scope]$Scope, [string[]]$Open) {
    $all = [System.Collections.Generic.List[Brought]]::new()
    foreach ($one in [System.Linq.Enumerable]::OrderBy([Brought[]]$Scope.brings, [Func[Brought, int]] { $args[0].at })) {
        if ($one.file -eq '') { $all.Add($one); continue }
        if ($one.file -in $Open) { continue }
        $provider = Get-Source $one.file
        $inner = $provider.unread -ne '' ? @([Brought]::new()) : (Get-Brought $provider.script ($Open + $one.file))
        foreach ($item in $inner) {
            $brought = [Brought]::new()
            $brought.at = $one.at
            $brought.function = $item.function
            # The place of this dot-source says nothing of a condition in the file.
            $brought.under = [string]::Join('; ', @(@($one.under, $item.under) -ne ''))
            $brought.region = $item.under -eq '' ? $one.region : $null
            $brought.leaked = $one.leaked -or $item.leaked
            $all.Add($brought)
        }
    }
    return , $all.ToArray()
}

function Initialize-Scope([Scope]$Scope) {
    if ($null -ne $Scope.named) { return }
    $Scope.all = Get-Brought $Scope @($Scope.path)
    $Scope.named = [System.Collections.Generic.Dictionary[string, object]]::new($IGNORE_CASE)
    $Scope.unknown = [System.Collections.Generic.List[int]]::new()
    for ($at = 0; $at -lt $Scope.all.Count; $at++) {
        $function = $Scope.all[$at].function
        if ($null -eq $function) { $Scope.unknown.Add($at); continue }
        if (-not $Scope.named.ContainsKey($function.name)) { $Scope.named[$function.name] = [System.Collections.Generic.List[int]]::new() }
        $Scope.named[$function.name].Add($at)
    }
}

# What can give $Name a meaning in $Scope, the last one first.
function Get-Meanings([Scope]$Scope, [string]$Name) {
    Initialize-Scope $Scope
    $places = [System.Collections.Generic.List[int]]::new($Scope.unknown)
    if ($Scope.named.ContainsKey($Name)) { $places.AddRange($Scope.named[$Name]) }
    $places.Sort()
    $places.Reverse()
    return $places
}

# PowerShell looks a function up when the command runs: in the scope it runs
# in, then outwards. What is brought into the command's own scope has happened
# in the order of the source; for the scopes around it, whose code may be
# further on by then, every definition counts.
function Resolve-Call([Call]$Call) {
    $start = $Call.node.Extent.StartOffset
    $own = $true
    for ($scope = $Call.scope; $null -ne $scope; $scope = $scope.outer) {
        $decided = $false
        foreach ($at in Get-Meanings $scope $Call.name) {
            $one = $scope.all[$at]
            $under = $one.under
            if ($null -ne $one.region -and $one.region.StartOffset -le $one.at -and $one.at -lt $start -and $start -lt $one.region.EndOffset) {
                $under = ''
            }
            if ($own -and $one.at -ge $start) {
                # Later in the text, but before it in the next round of a loop.
                $again = $false
                foreach ($loop in $Call.loops) { $again = $again -or ($loop.StartOffset -le $one.at -and $one.at -lt $loop.EndOffset) }
                if (-not $again) { continue }
                $under = 'an earlier round of the loop'
            }
            if ($null -eq $one.function) { $Call.depends = $true; continue }
            if (-not $Call.targets.Contains($one.function)) { $Call.targets.Add($one.function) }
            $Call.unsure = $Call.unsure -or $one.leaked
            if ($under -ne '' -and -not $Call.under.Contains($under)) { $Call.under.Add($under) }
            if ($under -ne '' -or $one.leaked) { continue }
            $decided = $true
            if ($own) { break }
        }
        if ($decided) { $Call.settled = $null -ne $scope.outer; return }
        $own = $false
    }
    $Call.open = $true
}

# A function sees what its callers have in their own scopes before what its
# file has. So where one of them defines a name for itself, the functions it
# reaches can mean that one.
function Add-CallersScopes([Source]$Source) {
    foreach ($scope in $Source.inner) {
        Initialize-Scope $scope
        if ($scope.all.Count -eq 0) { continue }
        $reached = [System.Collections.Generic.HashSet[Declared]]::new()
        $before = -1
        while ($before -ne $reached.Count) {
            $before = $reached.Count
            foreach ($call in $Source.calls) {
                if (-not (Test-Inside $call $scope $reached)) { continue }
                foreach ($target in $call.targets) { if ($target.path -eq $Source.path) { $null = $reached.Add($target) } }
            }
        }
        foreach ($call in $Source.calls) {
            if ($call.settled -or $call.name -eq '' -or (Test-Inside $call $scope $null) -or -not (Test-Inside $call $null $reached)) { continue }
            foreach ($at in Get-Meanings $scope $call.name) {
                $function = $scope.all[$at].function
                if ($null -eq $function) { $call.depends = $true } elseif (-not $call.targets.Contains($function)) { $call.targets.Add($function) }
                # It is not in effect for every caller.
                $call.unsure = $true
            }
        }
    }
}

# Whether $Call lies in $Scope or in one of $Functions.
function Test-Inside([Call]$Call, [Scope]$Scope, $Functions) {
    if ($null -ne $Scope) {
        for ($around = $Call.scope; $null -ne $around; $around = $around.outer) { if ([object]::ReferenceEquals($around, $Scope)) { return $true } }
    }
    if ($null -ne $Functions) {
        for ($around = $Call.function; $null -ne $around; $around = $around.parent) { if ($Functions.Contains($around)) { return $true } }
    }
    return $false
}

# --- The answer --------------------------------------------------------------

function Get-Internal([string]$Path, [string]$Key) {
    return [ordered]@{ origin = 'INTERNAL'; target = $Key; proof = @{ candidate = @{ path = $Path } } }
}

function Get-Uncertain([string]$Why) {
    return [ordered]@{ origin = 'UNKNOWN'; target = $null; proof = @{ uncertain = @{ reason = $Why } } }
}

# One reference of $Facts: a link to the one $Target, or a gap that says $Why;
# both when the target is in effect only $Under something.
function Add-Reference($Facts, [string]$Path, [string]$Relation, [string]$Owner, $Span, [string]$Expression, [string[]]$Conditions,
    [string]$Rule, [string]$Why, $Target, [string]$Confidence, $Alternatives, [string]$Under) {
    $site = "$Relation $($Span.Values)"
    $known = 0
    $null = $Facts.places.TryGetValue($site, [ref]$known)
    $Facts.places[$site] = $known + 1
    foreach ($alternative in $Alternatives) {
        $alternative.condition = $Under -ne '' -and $null -ne $alternative.target ? $Under : $null
        $alternative.expression = $Expression
        $alternative.module = $null
        $alternative.rule = $Rule
    }
    $Facts.origins.Add([ordered]@{
            source = $Owner; relation = $Relation; span = $Span; discriminator = $known; alternatives = $Alternatives
        })
    if ($Why -ne '') {
        $candidates = [System.Collections.Generic.SortedSet[string]]::new([System.StringComparer]::Ordinal)
        foreach ($alternative in $Alternatives) { if ($Under -eq '' -and $null -ne $alternative.target) { $null = $candidates.Add($alternative.target) } }
        $Facts.gaps.Add([ordered]@{
                code = $Under -ne '' ? 'PARTIAL_TARGET' : 'UNRESOLVED'; path = $Path; detail = $Why; analyzer = $ID; candidates = $candidates
                expression = $Expression; relation = $Relation; span = $Span
            })
        if ($Under -eq '') { return }
        $Conditions = @($Conditions) + $Under
    }
    $Facts.edges.Add([ordered]@{
            source = $Owner; relation = $Relation; target = $Target.key; target_path = $Target.path
            conditions = $Conditions; expression = $Expression; evidence = @($Facts.evidence.Count)
        })
    $Facts.evidence.Add([ordered]@{
            span = $Span; analyzer = $ID; analyzer_version = $VERSION; confidence = $Confidence; method = $METHOD
        })
}

function Get-Facts([Source]$Source, $Relations) {
    $path = $Source.path
    $file = "Os:$path"
    $facts = @{ places = [System.Collections.Generic.Dictionary[string, int]]::new() }
    foreach ($part in 'edges', 'evidence', 'gaps', 'nodes', 'origins') { $facts[$part] = [System.Collections.Generic.List[object]]::new() }
    if ($Source.unread -ne '') {
        $gap = [ordered]@{ code = 'PARSE_FAILED'; path = $path; detail = $Source.unread; analyzer = $ID }
        if ($null -ne $Source.unreadAt) { $gap.span = $Source.unreadAt }
        $facts.gaps.Add($gap)
        return $facts
    }
    foreach ($dot in $Source.dots) {
        $target = @{ key = "Os:$($dot.file)"; path = $dot.file }
        $means = $dot.why -ne '' ? (Get-Uncertain $dot.why) : (Get-Internal $target.path $target.key)
        Add-Reference $facts $path 'IMPORTS' $file (Get-Span $Source $dot.node.Extent) (Get-Excerpt ". $($dot.node.Extent.Text)") `
            $dot.conditions 'dot-source' $dot.why $target 'EXACT' @($means)
    }
    if ($Relations.Contains('DEFINES')) {
        foreach ($declared in $Source.functions) {
            $facts.nodes.Add([ordered]@{ key = $declared.key; kind = 'FUNCTION'; name = $declared.name; native_kind = $declared.native })
            $nested = $null -ne $declared.parent
            Add-Reference $facts $path ($nested ? 'CONTAINS' : 'DEFINES') ($nested ? $declared.parent.key : $file) $declared.span `
                "$($declared.native) $($declared.name)" @() 'declaration' '' $declared 'EXACT' @(Get-Internal $path $declared.key)
        }
        foreach ($type in $Source.types) {
            Add-Reference $facts $path 'DEFINES' $file (Get-Span $Source $type.Extent) (Get-Excerpt $type.Extent.Text) @() 'declaration' `
                $UNMODELED $null '' @(Get-Uncertain $UNMODELED)
        }
    }
    if (-not $Relations.Contains('CALLS')) { return $facts }
    foreach ($call in $Source.calls) { if ($call.name -ne '') { Resolve-Call $call } }
    Add-CallersScopes $Source
    foreach ($call in $Source.calls) {
        $why = ''
        if ($call.name -eq '') { $why = $NAMELESS }
        elseif ($call.depends) { $why = $DEPENDS }
        elseif ($call.targets.Count -eq 0) { $why = $NOWHERE }
        elseif ($call.targets.Count -gt 1) { $why = $SEVERAL }
        elseif ($call.unsure) { $why = $UNSURE }
        elseif ($null -ne $ExecutionContext.SessionState.InvokeCommand.GetCommand($call.name, 'Alias')) { $why = $ALIASED }
        elseif ($call.open) { $why = $CONDITIONAL }
        # The target is supported, and there can be another one or none.
        $under = $why -eq $CONDITIONAL ? (Get-Excerpt "definition under: $([string]::Join(' | ', $call.under))") : ''
        $means = [System.Collections.Generic.List[object]]::new()
        foreach ($target in $call.targets) {
            $means.Add((Get-Internal $target.path $target.key))
            if ($why -in '', $CONDITIONAL) { $LINKED[$target.key] = $target }
        }
        if ($why -notin '', $SEVERAL) { $means.Add((Get-Uncertain $why)) }
        Add-Reference $facts $path 'CALLS' ($null -ne $call.function ? $call.function.key : $file) (Get-Span $Source $call.node.Extent) `
            (Get-Excerpt $call.node.Extent.Text) $call.conditions 'function lookup' $why ($call.targets.Count -gt 0 ? $call.targets[0] : $null) `
            'INFERRED' $means $under
    }
    return $facts
}

function Get-Digest([byte[]]$Bytes) {
    return 'sha256:' + [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($Bytes)).ToLowerInvariant()
}

function Write-Answer($Answer) {
    $stdout = [Console]::OpenStandardOutput()
    $stdout.Write([System.Text.Json.JsonSerializer]::SerializeToUtf8Bytes($Answer, [object]))
    $stdout.Flush()
}

$own = [ordered]@{
    id = $ID; version = $VERSION; protocol_version = $PROTOCOL_VERSION
    host = [ordered]@{ id = 'powershell'; version = $PSVersionTable.PSVersion.ToString() }
}
if ($args.Count -ne 1) {
    [Console]::Error.WriteLine('usage: adapter.ps1 <job.json> | --version')
    exit 2
}
if ($args[0] -ceq '--version') {
    Write-Answer $own
    exit 0
}

$clock = [System.Diagnostics.Stopwatch]::StartNew()
$job = [System.Text.Json.JsonDocument]::Parse([System.IO.File]::ReadAllText($args[0])).RootElement
if ($job.GetProperty('protocol_version').GetInt32() -ne $PROTOCOL_VERSION) { throw "the job's protocol is not $PROTOCOL_VERSION" }
$content = [System.IO.File]::ReadAllBytes($job.GetProperty('sources').GetString())
# Of every file of the job by its path; the paths as Windows finds them.
$BYTES = [System.Collections.Generic.Dictionary[string, byte[]]]::new()
$PATHS = [System.Collections.Generic.Dictionary[string, string]]::new($IGNORE_CASE)
$SOURCES = [System.Collections.Generic.Dictionary[string, Source]]::new()
$LINKED = [System.Collections.Generic.SortedDictionary[string, Declared]]::new([System.StringComparer]::Ordinal)
$asked = [System.Collections.Generic.List[string]]::new()
foreach ($entry in $job.GetProperty('entries').EnumerateArray()) {
    $path = $entry.GetProperty('path').GetString()
    $at = $entry.GetProperty('at')
    if ($at.ValueKind -eq 'Null') { continue }
    $BYTES[$path] = [System.ArraySegment[byte]]::new($content, $at[0].GetInt32(), $at[1].GetInt32()).ToArray()
    if ($entry.GetProperty('namespace').ValueKind -ne 'Null') { $PATHS[$path] = $path }
    if ($entry.GetProperty('context').ValueKind -ne 'Null') { $asked.Add($path) }
}
$read = $clock.ElapsedMilliseconds

$relations = [System.Collections.Generic.HashSet[string]]::new()
foreach ($relation in $job.GetProperty('reference_origins').GetProperty('relations').EnumerateArray()) { $null = $relations.Add($relation.GetString()) }
$results = [System.Collections.Generic.List[object]]::new()
foreach ($path in $asked) {
    $facts = Get-Facts (Get-Source $path) $relations
    $results.Add([ordered]@{
            path              = $path
            sha256            = Get-Digest $BYTES[$path]
            facts             = [ordered]@{ edges = $facts.edges; evidence = $facts.evidence; gaps = $facts.gaps; nodes = $facts.nodes }
            reference_origins = $facts.origins
        })
}
# A link can end in a file nobody asked about: its nodes go with it.
$definitions = [ordered]@{}
foreach ($declared in $LINKED.Values) {
    if ($asked.Contains($declared.path)) { continue }
    if (-not $definitions.Contains($declared.path)) {
        $definitions[$declared.path] = [ordered]@{
            path = $declared.path; sha256 = Get-Digest $BYTES[$declared.path]; nodes = [System.Collections.Generic.List[object]]::new()
        }
    }
    $definitions[$declared.path].nodes.Add([ordered]@{
            key = $declared.key; kind = 'FUNCTION'; name = $declared.name; native_kind = $declared.native
        })
}
$own.request_id = $job.GetProperty('request_id').GetString()
$own.candidate = $job.GetProperty('candidate').GetString()
$own.results = $results
$own.definitions = [object[]]$definitions.Values
$own.measured = [ordered]@{ read_ms = $read; analysis_ms = $clock.ElapsedMilliseconds - $read }
Write-Answer $own
exit 0
