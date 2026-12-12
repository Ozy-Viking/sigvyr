use clap::{ColorChoice, Parser, Subcommand};
use tracing::level_filters::LevelFilter;

#[derive(Debug, Parser)]
#[command(version, about, long_about = None, styles = clap_color_help::default_styles())]
pub struct Cli {
    #[command(flatten)]
    color: colorchoice_clap::Color,
    #[command(flatten)]
    verbosity: clap_verbosity_flag::Verbosity,

    #[command(subcommand)]
    action: Action,

    /// Select a key by ID.
    #[arg(short, long, global = true)]
    key_id: Option<String>,
}

impl Cli {
    pub fn color_choice(&self) -> ColorChoice {
        self.color.color
    }

    pub fn log_level(&self) -> LevelFilter {
        self.verbosity.tracing_level_filter()
    }
}

#[derive(Debug, Subcommand)]
pub enum Action {
    Sign {
        files: Vec<String>,
        #[arg(from_global)]
        key_id: Option<String>,
    },
    Verify,
}
