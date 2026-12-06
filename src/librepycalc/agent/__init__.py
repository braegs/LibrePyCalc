"""Agent Mode: let Grok (xAI) read a range and propose changes.

``python -m librepycalc.agent ask`` reads a range from a running LibreOffice
(loopback UNO socket only), asks Grok, shows the proposal, and writes only
after the user approves. Grok's Python is shown, never run. No key, no network.
"""
