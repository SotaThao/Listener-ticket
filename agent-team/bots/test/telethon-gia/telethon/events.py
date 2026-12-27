class NewMessage:
    class Event:
        """Everything the message knows is also on the event."""

        def __init__(self, message):
            self.message = message

        def __getattr__(self, name):
            return getattr(self.message, name)
