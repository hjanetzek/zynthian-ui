// electra-one's native ElectraWidget item (the QML module beside libzynelectra.so, added to the
// import path by zynqt/electra_widget.py): loaded by ElectraWidgetCell only when the module is
// there (a file that imports a missing module doesn't load)
import ElectraWidget

ElectraWidget {}
