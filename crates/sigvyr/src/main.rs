use std::io::{self, IsTerminal};

use clap::{ColorChoice, Parser};
use sigvyr::prelude::*;

fn main() -> Result<()> {
    let args = Cli::parse();
    let ansi = match args.color_choice() {
        ColorChoice::Auto => {
            io::stderr().is_terminal() && std::env::var_os("NO_COLOR").is_none_or(|v| v.is_empty())
        }
        ColorChoice::Always => true,
        ColorChoice::Never => false,
    };

    tracing_subscriber::fmt()
        .with_max_level(args.log_level())
        .with_writer(io::stderr)
        .with_ansi(ansi)
        .init();

    tracing::debug!("Parsed command-line arguments");
    Ok(())
}
