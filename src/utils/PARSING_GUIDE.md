# Parsing Guide

## Overview

The `parser.py` module provides production-grade parsing for three core formats:
JSON, XML, and Markdown. Each parser is designed for reliability, streaming
support, and graceful error handling.

## Parser Selection Decision Tree

```mermaid
flowchart TD
    A["Input received"] --> B{"Input format?"}

    B -->|"Structured key-value"| C{"Contains nested objects?"}
    C -->|"Yes, arbitrary depth"| D["JSONParser"]
    C -->|"Flat or simple"| E["JSONParser\n(schema validation)"]

    B -->|"Tag-based markup"| F["XMLParser"]
    B -->|"Prose with formatting"| G["MarkdownParser"]
    B -->|"Raw text / unknown"| H{"Has --- frontmatter?"}
    H -->|"Yes"| G
    H -->|"No, has ``` blocks"| G
    H -->|"No, plain text"| I["TextSplitter\n(from text.py)"]

    D --> J{"Need streaming?"}
    J -->|"Yes (JSONL)"| K["JSONParser.stream_lines()"]
    J -->|"Yes (large array)"| L["JSONParser.stream_array()"]
    J -->|"No"| M["JSONParser.parse()"]

    F --> N{"Need XPath queries?"}
    N -->|"Yes"| O["XMLParser.find()"]
    N -->|"No, just parse"| P["XMLParser.parse()"]
    N -->|"Need dict?"| Q["XMLParser.to_dict()"]

    R{"Batch processing?"} -->|"Yes"| S["BatchParser"]
    S --> T["BatchParser.parse_many()"]
    S --> U["BatchParser.parse_files()"]

    style D fill:#e3f2fd
    style F fill:#e8f5e9
    style G fill:#fff3e0
    style S fill:#f3e5f5
```

## JSON Parsing Flow

```mermaid
flowchart TD
    A["JSONParser.parse(text)"] --> B{"strict mode?"}

    B -->|"Yes"| C["json.loads(text)"]
    B -->|"No"| D["_tolerant_preprocess()"]
    D --> D1["Strip // comments"]
    D1 --> D2["Remove trailing commas"]
    D2 --> C

    C --> E{"custom_decoder set?"}
    E -->|"Yes"| F["_apply_custom_decoder()\n(recursive)"]
    E -->|"No"| G{"schema set?"}

    F --> G

    G -->|"Yes"| H{"jsonschema installed?"}
    H -->|"Yes"| I["jsonschema.validate()"]
    H -->|"No"| J["Log warning\nSkip validation"]

    I -->|"Pass"| K["Return ParseResult"]
    I -->|"Fail"| L["Raise ValueError"]

    G -->|"No"| K
    J --> K

    style A fill:#e3f2fd
    style K fill:#c8e6c9
    style L fill:#ffcdd2
```

### JSON Streaming

```mermaid
flowchart LR
    A["stream_lines()"] --> B["Read line"]
    B --> C{"Empty line?"}
    C -->|"Yes"| B
    C -->|"No"| D["parse(stripped)"]
    D -->|"OK"| E["yield ParseResult"]
    D -->|"Error"| F{"strict?"}
    F -->|"Yes"| G["Raise"]
    F -->|"No"| H["Log warning, skip"]
    E --> B
    H --> B

    I["stream_array()"] --> J["Find [ bracket"]
    J --> K["raw_decode() per element"]
    K --> L["yield ParseResult"]
    K --> M{"] found?"}
    M -->|"No"| K
    M -->|"Yes"| N["Done"]
```

## XML Parsing Flow

```mermaid
flowchart TD
    A["XMLParser.parse(text)"] --> B["ET.fromstring(text)"]
    B -->|"XMLSyntaxError"| C["Raise ValueError"]
    B -->|"OK"| D["Return ParseResult\n(data=root Element)"]

    E["XMLParser.find(root, xpath)"] --> F{"Namespace map?"}
    F -->|"Yes"| G["root.iterfind(xpath, ns_map)"]
    F -->|"No"| H["root.iterfind(xpath)"]
    G --> I["Return List[Element]"]
    H --> I

    J["XMLParser.to_dict(element"] --> K{"Has children?"}
    K -->|"No"| L["Return {#text: text,\n@attributes: attrs}"]
    K -->|"Yes"| M["Recurse each child"]
    M --> N{"Same tag exists?"}
    N -->|"Yes"| O["Convert to list"]
    N -->|"No"| P["Set dict key"]
    O --> Q["Return merged dict"]
    P --> Q

    style A fill:#e8f5e9
    style D fill:#c8e6c9
    style C fill:#ffcdd2
```

## Markdown Parsing Flow

```mermaid
flowchart TD
    A["MarkdownParser.parse_document(text)"] --> B["extract_frontmatter(text)"]
    B --> B1{"--- delimiters found?"}
    B1 -->|"Yes"| B2["yaml.safe_load()"]
    B1 -->|"No"| B3["Return empty data"]
    B2 --> B4["Return Frontmatter\ndata, body, raw"]

    B4 --> C["extract_headings(body)"]
    C --> C1["Regex: ^#{1,6} \\s+(.+)"]
    C1 --> C2["Return List of\n(level, title) tuples"]

    B4 --> D["parse_tables(body)"]
    D --> D1["Scan for |...| rows"]
    D1 --> D2{"Separator line\n|---|---|?"}
    D2 -->|"Yes"| D3["Parse headers\nParse alignment"]
    D2 -->|"No"| D4["Not a table"]
    D3 --> D5["Collect row lines"]
    D5 --> D6["Return MarkdownTable"]

    B4 --> E["extract_code_blocks(body)"]
    E --> E1["Regex: ^```lang\\n...^```"]
    E1 --> E2["Return List[CodeBlock]"]

    B4 --> F["extract_links(body)"]
    F --> F1["Regex: [text](url)"]

    B4 --> G["extract_images(body)"]
    G --> G1["Regex: ![alt](url)"]

    C2 --> H["Assemble result dict"]
    D6 --> H
    E2 --> H
    F1 --> H
    G1 --> H

    style A fill:#fff3e0
    style H fill:#c8e6c9
```

## Error Handling Patterns

### Pattern 1: Strict vs Tolerant

```mermaid
flowchart TD
    A["Parser created"] --> B{"strict=True?"}

    B -->|"Yes"| C["Any parse error\n→ Raise immediately"]
    C --> D["Caller handles\nJSONDecodeError /\nValueError"]

    B -->|"No"| E["Errors collected\nas warnings"]
    E --> F["Malformed entries\nskipped with log"]
    F --> G["Partial results\nreturned"]

    style C fill:#ffcdd2
    style G fill:#fff9c4
```

### Pattern 2: Batch Error Collection

```mermaid
flowchart TD
    A["BatchParser.parse_many(texts)"] --> B["For each text:"]
    B --> C["Try parser.parse()"]
    C -->|"Success"| D["Append to results"]
    C -->|"Error"| E["Append (index, msg)\nto errors"]
    D --> F["Next text"]
    E --> F
    F -->|"Done"| G["Return\n(results, errors)"]

    style G fill:#c8e6c9
```

### Error Recovery Strategies

| Scenario | Strategy | Code Path |
|----------|----------|-----------|
| Malformed JSON line (streaming) | Skip + warn | `stream_lines()` non-strict |
| YAML frontmatter parse fail | Empty dict fallback | `extract_frontmatter()` |
| Missing jsonschema dep | Warning, no validation | `JSONParser.__init__` |
| Invalid XML | Raise `ValueError` | `XMLParser.parse()` |
| Unknown Markdown structure | Return empty list | All `extract_*` methods |

## Configuration Options

### JSONParser

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `schema` | `dict \| None` | `None` | JSON Schema for validation |
| `strict` | `bool` | `True` | Raise on any parse error |
| `custom_decoder` | `Callable \| None` | `None` | Transform leaf values |

### XMLParser

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `default_namespace` | `str \| None` | `None` | Default xmlns URI |

### BatchParser

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `parser` | `Parser` | (required) | Any of JSON/XML/Markdown parser |

## Usage Examples

### Basic JSON Parsing

```python
from src.utils import JSONParser, parse_json

# Simple
result = parse_json('{"name": "Alice", "age": 30}')
print(result.data)  # {"name": "Alice", "age": 30}

# With schema
schema = {
    "type": "object",
    "properties": {"name": {"type": "string"}},
    "required": ["name"],
}
parser = JSONParser(schema=schema, strict=False)
result = parser.parse('{"name": "Alice"}')
print(result.warnings)  # [] if clean
```

### Streaming JSON Lines

```python
parser = JSONParser(strict=False)
for result in parser.stream_lines("data.jsonl"):
    process(result.data)
```

### XML with XPath

```python
from src.utils import XMLParser

parser = XMLParser(default_namespace="http://example.com/ns")
result = parser.parse('<root xmlns="http://example.com/ns"><item>hello</item></root>')
root = result.data

items = parser.find(root, "default:item")  # using registered prefix
text = parser.find_text(root, "default:item")  # "hello"
as_dict = parser.to_dict(root)
```

### Markdown Structural Parse

```python
from src.utils import parse_markdown

doc = """---
title: My Post
tags: [python, utils]
---

# Introduction

Some text with a [link](https://example.com).

| Col A | Col B |
|-------|-------|
| 1     | 2     |

```python
print("hello")
```
"""

result = parse_markdown(doc)
print(result["frontmatter"])  # {"title": "My Post", "tags": [...]}
print(result["headings"])     # [(1, "Introduction")]
print(result["tables"])       # [MarkdownTable(...)]
print(result["code_blocks"])  # [CodeBlock(language="python", ...)]
print(result["links"])        # [{"text": "link", "url": "https://..."}]
```

### Batch Processing

```python
from src.utils import JSONParser, BatchParser

parser = BatchParser(JSONParser(strict=False))
results, errors = parser.parse_many([
    '{"valid": true}',
    'not json',
    '{"also_valid": 1}',
])
# results: [ParseResult, ParseResult]
# errors: [(1, "Expecting value: ...")]
```

### Markdown to Plain Text

```python
from src.utils import markdown_to_text

text = markdown_to_text("# Hello\n\n**Bold** and *italic* [link](url)")
# "Hello\n\nBold and italic link"
```
