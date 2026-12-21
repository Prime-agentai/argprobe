#!/usr/bin/env python3
"""A click CLI with one lax option (--limit typed as text) and one strict one (--count)."""

import click


@click.group()
def cli():
    """Notes, click edition."""


@cli.command()
@click.option("--count", type=click.IntRange(min=1), default=1, help="How many.")
@click.option("--limit", type=str, default="10", help="Maximum results.")
@click.option("--state", type=click.Choice(["open", "closed"]), help="Filter by state.")
@click.option("--config", type=click.Path(exists=True), help="Config file.")
def search(count, limit, state, config):
    """Search notes."""
    try:
        n = int(limit)
    except ValueError:
        n = 10  # the lax part: 'abc' quietly becomes the default
    click.echo(f"{count} {n} {state} {config}")


if __name__ == "__main__":
    cli()
