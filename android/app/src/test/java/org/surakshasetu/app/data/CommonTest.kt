package org.surakshasetu.app.data

import org.junit.Assert.assertEquals
import org.junit.Test

class CommonTest {
    @Test fun serverAddressIsCleanedUp() {
        assertEquals("http://10.0.2.2:8000", normalizeServer("Http://10.0.2.2:8000"))
        assertEquals("http://192.168.1.2:8000", normalizeServer(" 192.168.1.2:8000/ "))
        assertEquals("https://Example.org/api", normalizeServer("HTTPS://Example.org/api/"))
        assertEquals("", normalizeServer("  "))
    }

    @Test fun demoPrefixDropped() {
        assertEquals("Govt School, Adyar", shelterName("DEMO Govt School, Adyar"))
    }
}
