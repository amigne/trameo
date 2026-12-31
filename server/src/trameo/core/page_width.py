"""Display width of a page (#198): the values an entry of the tree may hold, and the
setting of a workspace or of an account for the new ones (#1039)."""

from typing import Literal, get_args

PageWidth = Literal["narrow", "wide", "full"]
PAGE_WIDTHS: tuple[str, ...] = get_args(PageWidth)
DEFAULT_PAGE_WIDTH: PageWidth = "narrow"
