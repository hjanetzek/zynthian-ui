// electra-one's native AntonWidget item (the QML module beside libanton.so, added to the
// import path by zynqt/electra_widget.py): loaded by ElectraWidgetCell only when the module is
// there (a file that imports a missing module doesn't load)
import AntonWidget

AntonWidget {}
