def classFactory(iface):
    from .plugin import LocationMapPlugin
    return LocationMapPlugin(iface)
