# Loaded as a Python UNO component. The formula service itself is the native
# library next to this file: a Python method cannot return a matrix inside an
# any, and Calc needs that shape for array results. Importing the helper
# publishes the Python class under a separate service name.
from librepycalc.calc.addin import g_ImplementationHelper
